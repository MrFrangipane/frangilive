import logging
import sys

from PySide6.QtWidgets import QApplication
from pyside6helpers import css
from pyside6helpers.main_window import MainWindow

from frangilive.bootstrap import build_app, default_config, start_app
from frangilive.resources import APP_STYLESHEET, THEME
from frangilive.ui.main_widget import MainWidget

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)

    #
    # App
    config = default_config()
    frangilive_app = build_app(config)
    start_app(frangilive_app, config)

    #
    # Ui
    app = QApplication(sys.argv)
    app.setApplicationName("Frangilive")
    app.setOrganizationName("Frangitron")
    app.aboutToQuit.connect(frangilive_app.save_project)
    css.load_theme(app, THEME, APP_STYLESHEET)

    main_container = MainWidget(app=frangilive_app)

    window = MainWindow()
    if sys.platform != "linux":
        window.resize(1024, 600)
    window.setCentralWidget(main_container)
    if sys.platform == "linux":
        window.showFullScreen()
    else:
        window.show()

    sys.exit(app.exec())
