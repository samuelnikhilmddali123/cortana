import unittest
from unittest import mock

from cortana import windows_control


class ResolveExecutableTests(unittest.TestCase):

    @mock.patch("cortana.windows_control.os.path.isfile", return_value=True)
    @mock.patch("cortana.windows_control.winreg.QueryValueEx", return_value=(r"C:\Apps\Chrome\chrome.exe", 1))
    @mock.patch("cortana.windows_control.winreg.OpenKey")
    @mock.patch("cortana.windows_control.shutil.which", return_value=None)
    def test_resolves_registered_executable(
        self,
        which,
        open_key,
        query_value,
        isfile,
    ):
        open_key.return_value.__enter__.return_value = mock.sentinel.key

        resolved = windows_control.resolve_executable("chrome.exe")

        self.assertEqual(resolved, r"C:\Apps\Chrome\chrome.exe")
        open_key.assert_called_once_with(
            windows_control.winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe",
        )

    @mock.patch("cortana.windows_control.subprocess.Popen")
    @mock.patch("cortana.windows_control.resolve_executable", return_value=r"C:\Apps\Chrome\chrome.exe")
    def test_open_application_launches_resolved_executable(
        self,
        resolve,
        popen,
    ):
        speak = mock.Mock()
        result = windows_control.open_application("open google chrome", speak)

        self.assertTrue(result)
        resolve.assert_called_once_with("chrome.exe")
        popen.assert_called_once_with(r"C:\Apps\Chrome\chrome.exe")
        speak.assert_called_once_with("Opening google chrome")

    @mock.patch("cortana.windows_control.win32gui.PostMessage")
    @mock.patch("cortana.windows_control.get_open_windows")
    def test_close_all_protects_explorer(self, get_open_windows, post_message):
        get_open_windows.return_value = [
            {"hwnd": 101, "title": "Program Manager", "process": "explorer.exe"},
            {"hwnd": 202, "title": "Notepad", "process": "notepad.exe"},
        ]
        speak = mock.Mock()

        result = windows_control.close_application("close everything", speak)

        self.assertTrue(result)
        post_message.assert_called_once_with(202, windows_control.win32con.WM_CLOSE, 0, 0)
        speak.assert_called_once_with("Closing all applications")

    @mock.patch("cortana.windows_control._get_endpoint_volume")
    def test_set_volume_clamps_and_unmutes(self, get_endpoint):
        endpoint = mock.Mock()
        endpoint.GetMute.return_value = 1
        get_endpoint.return_value = endpoint
        speak = mock.Mock()

        result = windows_control.set_volume(140, speak)

        self.assertEqual(result, 100)
        endpoint.SetMasterVolumeLevelScalar.assert_called_once_with(1.0, None)
        endpoint.SetMute.assert_called_once_with(0, None)
        speak.assert_called_once_with("Volume set to 100 percent.")


if __name__ == "__main__":
    unittest.main()
