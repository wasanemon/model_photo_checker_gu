# Third-party software

PhotoShelf is an independent personal utility. It is not affiliated with GU. Product images and other brand materials belong to their respective rights holders. The application package includes no GU photographs or user profiles.

The desktop package uses dynamically linked Qt and PySide6 (Qt for Python, LGPLv3). Users may replace those libraries or reverse engineer for debugging such changes. The build script and source are supplied in this repository. The upstream sources for Qt and PySide are available at https://download.qt.io/archive/qt/6.8/6.8.3/ and https://download.qt.io/official_releases/QtForPython/ . See https://www.gnu.org/licenses/lgpl-3.0.html for the LGPL.

The app includes Python, NumPy, OpenCV, Requests and their dependencies. Package notices are collected under licenses in the distribution. PyInstaller bundles the interpreter via its bootloader exception.

With face matching enabled only, PhotoShelf obtains two models separately from OpenCV Zoo. Their upstream terms are available with the models.
- [YuNet](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet)
- [SFace](https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface)

Source and rebuild instructions: https://github.com/wasanemon/model_photo_checker_gu
