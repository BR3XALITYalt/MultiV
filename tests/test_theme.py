import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from multiv_theme import (
    _multiv_palette,
    apply_ttkbootstrap_theme,
    register_ttkbootstrap_themes,
)


class RecordingStyle:
    def __init__(self):
        self.active_theme = None

    def theme_use(self, name):
        self.active_theme = name


class RecordingRoot:
    def __init__(self):
        self.options = {}

    def configure(self, **options):
        self.options.update(options)


class MultiVThemeTests(unittest.TestCase):
    def test_palette_uses_blue_material_colors(self):
        dark = _multiv_palette("dark")
        light = _multiv_palette("light")
        self.assertEqual(dark["background"], "#131314")
        self.assertEqual(dark["foreground"], "#e3e3e3")
        self.assertEqual(dark["accent"], "#a8c7fa")
        self.assertEqual(dark["selectionBackground"], "#0842a0")
        self.assertEqual(dark["mutedForeground"], "#c4c7c5")
        self.assertEqual(dark["outline"], "#8e918f")
        self.assertEqual(light["background"], "#f8fafd")
        self.assertEqual(light["foreground"], "#1f1f1f")
        self.assertEqual(light["accent"], "#0b57d0")
        self.assertEqual(light["selectionBackground"], "#d3e3fd")
        self.assertEqual(light["mutedForeground"], "#444746")
        self.assertEqual(light["outline"], "#747775")

    def test_unknown_theme_is_rejected(self):
        with self.assertRaises(ValueError):
            apply_ttkbootstrap_theme(None, RecordingStyle(), "automatic")

    def test_registers_blue_material_light_dark_theme_family(self):
        theme = Mock()
        with patch("ttkbootstrap.Theme", return_value=theme) as theme_factory:
            result = register_ttkbootstrap_themes()

        theme_factory.assert_called_once_with(
            name="multiv",
            primary="#0b57d0",
            secondary="#d3e3fd",
            success="#146c2e",
            info="#1a73e8",
            warning="#f9ab00",
            danger="#b3261e",
            neutral="#747775",
            light={"background": "#f8fafd", "foreground": "#1f1f1f"},
            dark={"background": "#131314", "foreground": "#e3e3e3"},
        )
        theme.register.assert_called_once_with()
        self.assertIs(result, theme.register.return_value)

    def test_apply_switches_theme_and_sets_root_surface(self):
        style = RecordingStyle()
        root = RecordingRoot()
        palette = apply_ttkbootstrap_theme(root, style, "dark")
        self.assertEqual(style.active_theme, "multiv-dark")
        self.assertEqual(root.options["background"], "#131314")
        self.assertEqual(palette["accent"], "#a8c7fa")

    def test_browser_panel_uses_single_blue_material_stylesheet(self):
        import web_gui

        for page in (web_gui.LOGIN_HTML, web_gui.DASHBOARD_HTML):
            self.assertEqual(page.count("<style>"), 1)
            self.assertIn("--primary:#0b57d0", page)
            self.assertNotIn("color-scheme: dark", page)
            self.assertNotIn("Lexend", page)

    def test_ttkbootstrap_style_uses_its_supported_constructor(self):
        source = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
        root_creation = source.index("root = tk.Tk()")
        style_creation = source.index("theme_style = ttk.Style()")
        self.assertLess(root_creation, style_creation)
        self.assertNotIn("ttk.Style(master=root)", source)

    def test_buttons_use_ttkbootstrap_rounded_variants(self):
        source = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
        self.assertIn('bootstyle="primary round" if kind == "primary" else "secondary round"', source)
        self.assertIn('bootstyle="secondary round"', source)

    def test_output_provider_rows_use_drag_handles_not_dropdown_menus(self):
        source = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
        self.assertIn('"<ButtonPress-1>"', source)
        self.assertIn('"<B1-Motion>"', source)
        self.assertIn('"<ButtonRelease-1>"', source)
        self.assertIn("drag_output_provider", source)
        self.assertNotIn("output_row_menus", source)
        self.assertNotIn("ttk.Menubutton(header, text=", source)

    def test_mouse_wheel_uses_pixel_based_eased_scrolling(self):
        source = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
        self.assertIn("SCROLL_PIXELS_PER_NOTCH = 48", source)
        self.assertIn("SCROLL_EASE_FACTOR = 0.72", source)
        self.assertIn("SCROLL_MAX_STEP_PIXELS = 72", source)
        self.assertIn('canvas.yview_scroll(units, "units")', source)
        self.assertNotIn("canvas.yview_scroll(step, \"units\")", source)

    def test_fatal_startup_errors_are_visible_and_fail_nonzero(self):
        source = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
        self.assertIn('messagebox.showerror("MultiV could not start", summary)', source)
        self.assertIn("raise SystemExit(1) from exc", source)

    def test_standard_widgets_use_ttkbootstrap(self):
        source = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
        self.assertIn("import ttkbootstrap as ttk", source)
        for widget in (
            "ttk.Frame(", "ttk.Label(", "ttk.Button(", "ttk.Entry(",
            "ttk.Combobox(", "ttk.Checkbutton(", "ttk.Scale(",
            "ttk.Canvas(", "ttk.Listbox(", "ttk.Text(",
            "ttk.Toplevel(", "ttk.Menu(",
        ):
            self.assertIn(widget, source)
        self.assertIn('bootstyle="primary"', source)
        self.assertNotIn("sv_ttk", source)
        self.assertNotIn("sun_valley_theme", source)

    def test_classic_tk_is_retained_for_variables_and_runtime_primitives(self):
        source = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
        self.assertIn("root = tk.Tk()", source)
        self.assertIn("tk.StringVar(", source)
        self.assertIn("tk.BooleanVar(", source)
        for widget in ("Canvas", "Listbox", "Text", "Toplevel", "Menu"):
            self.assertNotRegex(source, rf"(?<!t)tk\.{widget}\(")

    def test_image_labels_use_ttkbootstrap(self):
        source = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
        self.assertIn("label = ttk.Label(", source)


if __name__ == "__main__":
    unittest.main()
