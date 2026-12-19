from pathlib import Path

# pyside6helpers theme the app runs with, also where icon colours come from (see frangilive.ui.icons)
THEME = "dark-touch.qss"

# Frangilive QSS layer, appended after the pyside6helpers theme (see pyside6helpers.css.load_theme)
APP_STYLESHEET = Path(__file__).parent / "frangilive.qss"
