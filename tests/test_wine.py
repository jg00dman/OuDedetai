import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ou_dedetai import wine


class TestPrintingSetup(unittest.TestCase):
    def test_set_font_replacements_writes_multi_sz_per_family(self):
        app = mock.Mock()
        with mock.patch.object(wine, "run_wine_during_install") as run, \
                mock.patch.object(wine, "wineserver_wait"):
            wine.set_font_replacements(app, "/fake/wine64")

        self.assertEqual(run.call_count, len(wine.FONT_REPLACEMENTS))
        for call, (family, replacements) in zip(run.call_args_list, wine.FONT_REPLACEMENTS.items()):
            args = call.kwargs["exe_args"]
            self.assertEqual(call.kwargs["exe"], "reg")
            self.assertEqual(args[1], "HKCU\\Software\\Wine\\Fonts\\Replacements")
            self.assertEqual(args[args.index("/v") + 1], family)
            self.assertEqual(args[args.index("/t") + 1], "REG_MULTI_SZ")
            self.assertEqual(args[args.index("/d") + 1], "\\0".join(replacements))

    def test_configure_printing_disables_xps_om_and_xpsprint(self):
        app = mock.Mock()
        with mock.patch.object(wine, "wine_reg_install") as install:
            wine.configure_printing(app, "/fake/wine64")

        reg_text = install.call_args.args[2]
        self.assertTrue(reg_text.startswith("REGEDIT4"))
        self.assertIn(
            "[HKEY_CURRENT_USER\\Software\\Microsoft\\.NETFramework\\Windows Presentation Foundation\\Printing]",
            reg_text,
        )
        self.assertIn('"DisableXPSOMPrinting"=dword:00000001', reg_text)
        self.assertIn('"xpsprint"=""', reg_text)


class TestLogosUpdates(unittest.TestCase):
    def release_of(self, version_output):
        with mock.patch.object(wine.subprocess, "check_output", return_value=version_output + "\n"):
            release, _ = wine.get_wine_release("/fake/wine")
        return release

    def test_oinos_build_supports_updates(self):
        release = self.release_of("wine-11.21 (oinos)")
        self.assertEqual((release.major, release.minor, release.release), (11, 21, "oinos"))
        self.assertTrue(wine.wine_supports_logos_updates(release))

    def test_oinos_git_build_supports_updates(self):
        self.assertTrue(wine.wine_supports_logos_updates(self.release_of("wine-11.21-212-gc66925d1e (oinos)")))

    def test_other_builds_keep_updates_suppressed(self):
        for output in ("wine-11.21", "wine-11.0", "wine-10.15 (Staging)", "wine-11.21-212-gc66925d1e"):
            with self.subTest(output=output):
                self.assertFalse(wine.wine_supports_logos_updates(self.release_of(output)))
        self.assertFalse(wine.wine_supports_logos_updates(None))

    def test_allow_logos_updates_lists_msix_registration(self):
        app = mock.Mock()
        with tempfile.TemporaryDirectory() as prefix:
            app.conf.wine_prefix = prefix
            with mock.patch.object(wine, "run_wine_during_install") as run:
                wine.allow_logos_updates(app, "/fake/wine")
        args = run.call_args.kwargs["exe_args"]
        self.assertEqual(run.call_args.kwargs["exe"], "reg")
        self.assertEqual(args[1], "HKCU\\Software\\Wine\\MSI")
        self.assertEqual(args[args.index("/v") + 1], "IgnoreFailedActions")
        self.assertEqual(args[args.index("/t") + 1], "REG_MULTI_SZ")
        self.assertEqual(args[args.index("/d") + 1], "RegisterStubMsixPackage")

    def test_allow_logos_updates_skips_wine_when_already_set(self):
        app = mock.Mock()
        with tempfile.TemporaryDirectory() as prefix:
            app.conf.wine_prefix = prefix
            Path(prefix, "user.reg").write_text(
                'WINE REGISTRY Version 2\n\n'
                '[Software\\\\Wine\\\\MSI] 1794782950\n'
                '#time=1dc5677a9e2b3c8\n'
                '"IgnoreFailedActions"=str(7):"RegisterStubMsixPackage\\0"\n\n'
                '[Software\\\\Wine\\\\X11 Driver] 1794782950\n'
            )
            self.assertTrue(wine.logos_updates_allowed(app))
            with mock.patch.object(wine, "run_wine_during_install") as run:
                wine.allow_logos_updates(app, "/fake/wine")
        run.assert_not_called()

    def test_logos_updates_not_allowed_when_value_missing(self):
        app = mock.Mock()
        with tempfile.TemporaryDirectory() as prefix:
            app.conf.wine_prefix = prefix
            self.assertFalse(wine.logos_updates_allowed(app))
            Path(prefix, "user.reg").write_text(
                '[Software\\\\Wine\\\\MSI] 1\n"Other"="x"\n\n'
                '[Software\\\\Wine\\\\X11 Driver] 1\n"IgnoreFailedActions"="RegisterStubMsixPackage"\n'
            )
            self.assertFalse(wine.logos_updates_allowed(app))


class TestWineVersionCache(unittest.TestCase):
    def test_version_is_asked_once_per_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp, "wine")
            binary.write_text("#!/bin/sh\n")
            cache = Path(tmp, "cache", "wine-versions.json")
            with mock.patch.object(wine, "WINE_VERSION_CACHE_PATH", cache), \
                    mock.patch.object(wine.subprocess, "check_output", return_value="wine-11.22 (oinos)\n") as run:
                first, _ = wine.get_wine_release(str(binary))
                second, _ = wine.get_wine_release(str(binary))
                self.assertEqual(run.call_count, 1)
                self.assertEqual(first, second)
                self.assertEqual((second.major, second.minor, second.release), (11, 22, "oinos"))

                # A replaced binary (new size/time) is asked again
                binary.write_text("#!/bin/sh\n# newer build\n")
                os.utime(binary, ns=(1, 2))
                wine.get_wine_release(str(binary))
                self.assertEqual(run.call_count, 2)


if __name__ == "__main__":
    unittest.main()
