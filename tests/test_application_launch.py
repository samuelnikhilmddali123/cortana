import unittest
from unittest import mock

import main


class ResolveExecutableTests(unittest.TestCase):

    @mock.patch("main.os.path.isfile", return_value=True)
    @mock.patch("main.winreg.QueryValueEx", return_value=(r"C:\Apps\Chrome\chrome.exe", 1))
    @mock.patch("main.winreg.OpenKey")
    @mock.patch("main.shutil.which", return_value=None)
    def test_resolves_registered_executable(
        self,
        which,
        open_key,
        query_value,
        isfile
    ):
        open_key.return_value.__enter__.return_value = mock.sentinel.key

        resolved = main.resolve_executable("chrome.exe")

        self.assertEqual(resolved, r"C:\Apps\Chrome\chrome.exe")
        open_key.assert_called_once_with(
            main.winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe"
        )

    @mock.patch("main.speak")
    @mock.patch("main.subprocess.Popen")
    @mock.patch("main.resolve_executable", return_value=r"C:\Apps\Chrome\chrome.exe")
    def test_open_application_launches_resolved_executable(
        self,
        resolve,
        popen,
        speak
    ):
        main.open_application("open google chrome")

        resolve.assert_called_once_with("chrome.exe")
        popen.assert_called_once_with(r"C:\Apps\Chrome\chrome.exe")
        speak.assert_called_once_with("Opening google chrome")


if __name__ == "__main__":
    unittest.main()
