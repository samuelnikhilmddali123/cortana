import unittest
from unittest import mock

from cortana.chrome_profiles import ChromeProfile, find_chrome_profile
from cortana.parser import CommandRouter
from cortana.screen_agent import ScreenAgent, ScreenElement
from cortana.youtube_control import YouTubeController


SAMPLE_PROFILES = [
    ChromeProfile(1, "Default", "Nikhil", "Nikhil Maddali", "mnikhil2401@gmail.com"),
    ChromeProfile(2, "Profile 1", "maddali", "maddali nikhil", "nikhilmaddali147@gmail.com"),
    ChromeProfile(3, "Profile 10", "Samuelnikhil", "Samuelnikhil Maddali", "samuelnikhilmaddali123@gmail.com"),
]


class ChromeProfileTests(unittest.TestCase):

    def test_matches_spaced_name_against_samuelnikhil(self):
        found = find_chrome_profile("go with samuel nikhil maddali", profiles=SAMPLE_PROFILES)
        self.assertIsNotNone(found)
        self.assertEqual(found.folder, "Profile 10")

    def test_matches_number_and_ordinal(self):
        self.assertEqual(find_chrome_profile("3", profiles=SAMPLE_PROFILES).folder, "Profile 10")
        self.assertEqual(find_chrome_profile("account 2", profiles=SAMPLE_PROFILES).folder, "Profile 1")
        self.assertEqual(find_chrome_profile("third", profiles=SAMPLE_PROFILES).folder, "Profile 10")


class RealChromeWorkflowTests(unittest.TestCase):

    def test_open_youtube_prompts_then_opens_chosen_profile(self):
        yt = mock.Mock(spec=YouTubeController)
        yt.is_youtube_open.return_value = False
        router = CommandRouter(youtube=yt)
        speak = mock.Mock()

        with (
            mock.patch("cortana.chrome_profiles.list_chrome_profiles", return_value=SAMPLE_PROFILES),
            mock.patch("cortana.chrome_profiles.open_chrome_profile", return_value=True) as open_profile,
        ):
            router.process_command("open youtube", speak)
            self.assertTrue(router.context.pending_profile_choice)
            open_profile.assert_not_called()

            router.process_command("go with samuel nikhil maddali", speak)
            self.assertFalse(router.context.pending_profile_choice)
            open_profile.assert_called_once_with(SAMPLE_PROFILES[2], url="https://www.youtube.com")
            self.assertEqual(router.context.active_target, "youtube")

    def test_search_bar_and_type_and_enter(self):
        yt = mock.Mock(spec=YouTubeController)
        screen = mock.Mock(spec=ScreenAgent)
        router = CommandRouter(youtube=yt, screen=screen)
        speak = mock.Mock()

        router.process_command("go to search bar", speak)
        screen.focus_search_bar.assert_called_once_with(speak)

        with (
            mock.patch("cortana.windows_control.type_text") as type_text,
            mock.patch("cortana.windows_control.press_shortcut") as press_shortcut,
        ):
            router.process_command("type python tutorials and press enter", speak)
            type_text.assert_called_once_with("python tutorials")
            press_shortcut.assert_called_once_with("enter")

    def test_read_screen_and_click_number(self):
        yt = mock.Mock(spec=YouTubeController)
        screen = mock.Mock(spec=ScreenAgent)
        router = CommandRouter(youtube=yt, screen=screen)
        speak = mock.Mock()

        router.process_command("what is on my screen", speak)
        screen.describe_screen.assert_called_once_with(speak)

        router.process_command("click 3", speak)
        screen.click_element.assert_called_once_with("3", speak)


class ScreenAgentTests(unittest.TestCase):

    def test_focus_search_bar_on_youtube_uses_slash_shortcut(self):
        agent = ScreenAgent()
        speak = mock.Mock()

        with (
            mock.patch.object(
                agent,
                "get_active_window_info",
                return_value={"hwnd": 1, "title": "YouTube - Google Chrome", "process": "chrome.exe", "is_browser": True, "is_youtube": True},
            ),
            mock.patch("cortana.screen_agent.pyautogui.press") as press,
        ):
            ok = agent.focus_search_bar(speak)

        self.assertTrue(ok)
        press.assert_called_once_with("/")

    def test_click_element_by_cached_number(self):
        agent = ScreenAgent()
        fake_ctrl = mock.Mock()
        fake_invoke = mock.Mock()
        fake_ctrl.GetInvokePattern.return_value = fake_invoke
        agent.last_elements = [ScreenElement(1, "Search", "ButtonControl", fake_ctrl)]
        speak = mock.Mock()

        ok = agent.click_element("1", speak)

        self.assertTrue(ok)
        fake_invoke.Invoke.assert_called_once()
        speak.assert_called_once_with("Clicked Search.")

    def test_fuzzy_youtube_video_match_jai_balayya(self):
        agent = ScreenAgent()
        toolbar_ctrl = mock.Mock()
        video_ctrl = mock.Mock()
        video_invoke = mock.Mock()
        video_ctrl.GetInvokePattern.return_value = video_invoke
        speak = mock.Mock()

        elements = [
            ScreenElement(1, "View site information", "ButtonControl", toolbar_ctrl),
            ScreenElement(
                2,
                "Full Video: Jai Balayya Song [4K] | Akhanda | Nandamuri Balakrishna",
                "HyperlinkControl",
                video_ctrl,
            ),
            ScreenElement(
                3,
                "Mix - Veera Simha Reddy - Jai Balayya Mass Anthem Lyric",
                "HyperlinkControl",
                mock.Mock(),
            ),
        ]

        with mock.patch.object(agent, "scan_interactive_elements", return_value=({}, elements)):
            ok = agent.click_element("jay balaya 4k akada", speak, prefer_content=True)

        self.assertTrue(ok)
        video_invoke.Invoke.assert_called_once()

    def test_tap_on_it_never_clicks_view_site_information(self):
        agent = ScreenAgent()
        toolbar_ctrl = mock.Mock()
        toolbar_invoke = mock.Mock()
        toolbar_ctrl.GetInvokePattern.return_value = toolbar_invoke
        agent.last_elements = [ScreenElement(1, "View site information", "ButtonControl", toolbar_ctrl)]
        speak = mock.Mock()

        ok = agent.click_element("it", speak)

        self.assertFalse(ok)
        toolbar_invoke.Invoke.assert_not_called()

    def test_filler_word_stripped_before_play_on_real_youtube(self):
        yt = mock.Mock(spec=YouTubeController)
        yt.is_youtube_open.return_value = False
        screen = mock.Mock(spec=ScreenAgent)
        screen.get_active_window_info.return_value = {"is_youtube": True}
        router = CommandRouter(youtube=yt, screen=screen)
        speak = mock.Mock()

        router.process_command("yeah play jai balayya", speak)

        screen.click_element.assert_called_once_with("jai balayya", speak, prefer_content=True)


if __name__ == "__main__":
    unittest.main()
