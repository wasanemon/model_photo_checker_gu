"""Opt-in on-device face comparison. Embeddings live only in memory."""

from pathlib import Path
from hashlib import sha256
import os
import requests
import cv2 as cv
import numpy as np

MODELS = {
    "face_detection_yunet/face_detection_yunet_2023mar.onnx": "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
    "face_recognition_sface/face_recognition_sface_2021dec.onnx": "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
}
THRESHOLD = 0.363
cv.setNumThreads(1)


def weights(root, item, digest):
    path = root / "models" / Path(item).name
    if not path.exists() or sha256(path.read_bytes()).hexdigest() != digest:
        response = requests.get(
            "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/"
            + item,
            timeout=(10, 90),
        )
        response.raise_for_status()
        if sha256(response.content).hexdigest() != digest:
            raise ValueError("照合モデルの検証に失敗しました。")
        path.parent.mkdir(exist_ok=True)
        tmp = path.with_suffix(".part")
        tmp.write_bytes(response.content)
        os.replace(tmp, path)
    return str(path)


class Matcher:
    def __init__(self, root):
        detector, model = [weights(root, k, v) for k, v in MODELS.items()]
        self.detect = cv.FaceDetectorYN.create(detector, "", (320, 320), 0.60)
        self.model = cv.FaceRecognizerSF.create(model, "")

    def vectors(self, data):
        img = cv.imdecode(np.frombuffer(data, np.uint8), cv.IMREAD_COLOR)
        if img is None:
            raise ValueError("画像を読み込めません。")
        h, w = img.shape[:2]
        if w > 720:
            img = cv.resize(img, (720, round(h * 720 / w)), interpolation=cv.INTER_AREA)
        self.detect.setInputSize((img.shape[1], img.shape[0]))
        faces = self.detect.detect(img)[1]
        if faces is None:
            return []
        result = []
        for face in faces:
            v = self.model.feature(self.model.alignCrop(img, face)).flatten()
            result.append(v / max(np.linalg.norm(v), 1e-8))
        return result

    def reference(self, paths):
        refs = []
        for p in paths:
            v = self.vectors(Path(p).read_bytes())
            if len(v) != 1:
                raise ValueError(
                    "比較写真は1人の顔がはっきり写った写真を選んでください。"
                )
            refs.extend(v)
        return np.asarray(refs)

    def matches(self, refs, vectors):
        return any(np.max(refs @ v) >= THRESHOLD for v in vectors)
