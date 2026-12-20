import unittest
from unittest import mock

from cortana.parser import CommandRouter, split_command_steps
from cortana import spotify_control
from cortana.youtube_control import YouTubeController


class CommandSplittingTests(unittest.TestCase):

    def test_splits_explicit_and_implicit_chains(self):
        self.assertEqual(
            split_command_steps("open spotify and play liked songs"),
            ["open spotify", "play liked songs"],
        )
        self.assertEqual(
            split_command_steps("open spotify and playing liked songs"),
            ["open spotify", "playing liked songs"],
        )
        self.assertEqual(
            split_command_steps("open youtube scroll down play that video"),
            ["open youtube", "scroll down", "play that video"],
        )

    def test_preserves_and_inside_song_and_search_queries(self):
        self.assertEqual(
            split_command_steps("play rock and roll"),
            ["play rock and roll"],
        )
        self.assertEqual(
            split_command_steps("search for cats and dogs"),
            ["search for cats and dogs"],
        )


class CommandRouterTests(unittest.TestCase):

    def test_spotify_liked_songs_chain(self):
        yt = mock.Mock(spec=YouTubeController)
        yt.is_youtube_open.return_value = False
        router = CommandRouter(youtube=yt)
        speak = mock.Mock()

        with (
            mock.patch("cortana.windows_control.open_application", return_value=True) as open_app,
            mock.patch("cortana.spotify_control.play_liked_songs", return_value=True) as play_liked,
        ):
            cont = router.process_command("open spotify and playing liked songs", speak)

        self.assertTrue(cont)
        open_app.assert_called_once_with("open spotify", speak)
        play_liked.assert_called_once_with(speak)

    def test_play_specific_song_auto_routes_to_spotify(self):
        yt = mock.Mock(spec=YouTubeController)
        yt.is_youtube_open.return_value = False
        router = CommandRouter(youtube=yt)
        speak = mock.Mock()

        with mock.patch("cortana.spotify_control.play_song", return_value=True) as play_song:
            router.process_command("play blinding lights", speak)

        play_song.assert_called_once_with("blinding lights", speak)

    def test_youtube_scroll_and_play_chain(self):
        yt = mock.Mock(spec=YouTubeController)
        yt.is_youtube_open.return_value = True
        router = CommandRouter(youtube=yt)
        speak = mock.Mock()

        with mock.patch("cortana.chrome_profiles.list_chrome_profiles", return_value=[]):
            router.process_command("open youtube scroll down play that video", speak)

        yt.open_url.assert_called_once_with("https://www.youtube.com")
        yt.scroll.assert_called_once_with(direction="down", amount=650, speak=speak)
        yt.play_video.assert_called_once_with("that video", speak=speak)

    def test_word_boundary_prevents_timer_matching_time(self):
        yt = mock.Mock(spec=YouTubeController)
        yt.is_youtube_open.return_value = False
        router = CommandRouter(youtube=yt)
        speak = mock.Mock()

        router.process_command("set a timer", speak)

        speak.assert_called_once()
        self.assertNotIn("The time is", speak.call_args.args[0])

    def test_shutdown_laptop_requires_confirmation(self):
        yt = mock.Mock(spec=YouTubeController)
        router = CommandRouter(youtube=yt)
        speak = mock.Mock()

        with mock.patch("cortana.windows_control.shutdown_pc") as shutdown_pc:
            router.process_command("shut down laptop", speak)
            shutdown_pc.assert_not_called()
            router.process_command("yes", speak)
            shutdown_pc.assert_called_once_with(speak)

    def test_shutdown_laptop_can_be_cancelled(self):
        yt = mock.Mock(spec=YouTubeController)
        router = CommandRouter(youtube=yt)
        speak = mock.Mock()

        with mock.patch("cortana.windows_control.shutdown_pc") as shutdown_pc:
            router.process_command("shut down laptop", speak)
            router.process_command("no", speak)
            shutdown_pc.assert_not_called()

    def test_open_youtube_and_search_stays_on_youtube(self):
        yt = mock.Mock(spec=YouTubeController)
        yt.is_youtube_open.return_value = True
        router = CommandRouter(youtube=yt)
        speak = mock.Mock()

        with mock.patch("cortana.chrome_profiles.list_chrome_profiles", return_value=[]):
            router.process_command("open youtube and search for python tutorials", speak)

        urls = [c.args[0] for c in yt.open_url.call_args_list]
        self.assertIn("https://www.youtube.com", urls)
        self.assertTrue(any("youtube.com/results?search_query=python+tutorials" in u for u in urls))
        yt.search_google.assert_not_called()

    def test_scroll_down_again_and_a_bit(self):
        yt = mock.Mock(spec=YouTubeController)
        yt.is_youtube_open.return_value = True
        router = CommandRouter(youtube=yt)
        router.context.active_target = "youtube"
        speak = mock.Mock()

        router.process_command("scroll down again", speak)
        yt.scroll.assert_called_with(direction="down", amount=650, speak=speak)

        router.process_command("scroll up a bit", speak)
        yt.scroll.assert_called_with(direction="up", amount=350, speak=speak)

    def test_pause_and_resume_spotify_uses_media_key(self):
        yt = mock.Mock(spec=YouTubeController)
        yt.is_youtube_open.return_value = True
        router = CommandRouter(youtube=yt)
        router.context.active_target = "youtube"
        speak = mock.Mock()

        with mock.patch("cortana.windows_control.send_media_key") as media_key:
            router.process_command("pause spotify", speak)
            router.process_command("resume spotify", speak)
            self.assertEqual(media_key.call_count, 2)
            media_key.assert_called_with("play_pause", speak)
        yt.control_video.assert_not_called()

    def test_open_known_website_uses_browser(self):
        yt = mock.Mock(spec=YouTubeController)
        router = CommandRouter(youtube=yt)
        speak = mock.Mock()

        with mock.patch("cortana.chrome_profiles.list_chrome_profiles", return_value=[]):
            router.process_command("open github", speak)

        yt.open_url.assert_called_once_with("https://github.com")
        speak.assert_called_once_with("Opening github.")


class SpotifyControlTests(unittest.TestCase):

    @mock.patch("cortana.spotify_control._click_uia_control", return_value=True)
    @mock.patch("cortana.spotify_control._find_content_play_button", return_value=mock.sentinel.btn)
    @mock.patch("cortana.spotify_control._wait_for_title_change_or_delay")
    @mock.patch("cortana.spotify_control.os.startfile")
    @mock.patch("cortana.spotify_control.ensure_spotify_ready", return_value=mock.sentinel.win)
    def test_play_liked_songs_opens_uri_and_clicks_play(
        self,
        ensure_ready,
        startfile,
        wait_delay,
        find_play,
        click_ctrl,
    ):
        speak = mock.Mock()
        result = spotify_control.play_liked_songs(speak)

        self.assertTrue(result)
        startfile.assert_called_once_with("spotify:collection:tracks")
        click_ctrl.assert_called_once_with(mock.sentinel.btn)
        speak.assert_called_once_with("Playing your liked songs on Spotify.")


class YouTubeSelectionTests(unittest.TestCase):

    def test_play_video_picks_visible_video_for_that_video(self):
        controller = YouTubeController()
        fake_page = mock.Mock()
        fake_page.is_closed.return_value = False
        fake_page.url = "https://www.youtube.com/"
        fake_page.evaluate.side_effect = [
            [
                {"href": "/watch?v=offscreen", "title": "Offscreen Video", "top": -400, "left": 0, "visible": False},
                {"href": "/watch?v=visible1", "title": "Visible First", "top": 120, "left": 0, "visible": True},
                {"href": "/watch?v=visible2", "title": "Visible Second", "top": 120, "left": 350, "visible": True},
            ],
            True,
        ]
        controller._page = fake_page
        speak = mock.Mock()

        result = controller.play_video("that video", speak=speak)

        self.assertTrue(result)
        second_eval_args = fake_page.evaluate.call_args_list[1][0]
        self.assertEqual(second_eval_args[1], "/watch?v=visible1")
        speak.assert_called_once_with("Playing Visible First.")


if __name__ == "__main__":
    unittest.main()
