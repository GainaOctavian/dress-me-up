FROM python:3.12-slim

ENV PYTHONPATH="/" \
    PYTHONUNBUFFERED=1 \
    U2NET_HOME=/models/rembg \
    FASHION_MODEL=/models/fashion \
    POSE_MODEL=/models/rtmpose/rtmpose-m.onnx

COPY app/backend/worker/requirements.txt /app/backend/worker/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/worker/requirements.txt

# bake the models into the image so the first job isn't a 1 GB download
RUN python -c "from rembg import new_session; new_session('u2net')"

# garment types and tags (worker/vision.py): Marqo FashionSigLIP, pinned by commit and hash
COPY app/backend/worker/fetch_models.py /tmp/fetch_models.py
RUN python /tmp/fetch_models.py /models/fashion

# body joints for photo measuring (worker/pose.py): RTMPose-m ONNX, pinned by hash
RUN python -c "import hashlib, io, os, urllib.request, zipfile; url = 'https://download.openmmlab.com/mmpose/v1/projects/rtmposev1/onnx_sdk/rtmpose-m_simcc-body7_pt-body7_420e-256x192-e48f03d0_20230504.zip'; data = urllib.request.urlopen(url).read(); assert hashlib.sha256(data).hexdigest() == 'f7fbb6c5c11a1bb70f3d445e4ddec5d144ea89ad5649c081ef976f9b24a0b741'; z = zipfile.ZipFile(io.BytesIO(data)); os.makedirs('/models/rtmpose'); open(os.environ['POSE_MODEL'], 'wb').write(z.read(next(n for n in z.namelist() if n.endswith('end2end.onnx'))))"

COPY app/backend/common /app/backend/common
COPY app/backend/worker /app/backend/worker

CMD ["python", "-m", "app.backend.worker.main"]
