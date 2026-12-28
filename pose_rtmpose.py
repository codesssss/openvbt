"""RTMPose-t/Halpe26, adapted to OpenVBT's existing normalized 2D landmark schema."""
import numpy as np

WIDTH, HEIGHT = 192, 256
MEAN = np.array([123.675, 116.28, 103.53], dtype=np.float32)
STD = np.array([58.395, 57.12, 57.375], dtype=np.float32)
# Halpe body points and the heel/big toe for each foot. Unsupported slots stay empty.
HALPE_TO_BODY = {
    5:11, 6:12, 7:13, 8:14, 9:15, 10:16,
    11:23, 12:24, 13:25, 14:26, 15:27, 16:28,
    20:31, 21:32, 24:29, 25:30,
}

class DesktopSimCC:
    def __init__(self, path):
        try:
            import onnxruntime as ort
        except ImportError as exc:
            raise RuntimeError('RTMPose-t 需要本机 ONNX Runtime。') from exc
        options=ort.SessionOptions()
        options.intra_op_num_threads=2
        options.inter_op_num_threads=1
        self.session=ort.InferenceSession(str(path),sess_options=options,providers=['CPUExecutionProvider'])

    def run(self, image):
        x,y=self.session.run(['simcc_x','simcc_y'],{'input':image})
        x,y=x[0],y[0]
        return np.column_stack((x.argmax(1)*.5,y.argmax(1)*.5,np.minimum(x.max(1),y.max(1))))

    def close(self):
        self.session=None

class RTMPoseT:
    def __init__(self, path, backend_factory=DesktopSimCC):
        self.backend=backend_factory(path)

    def detect(self, rgb, timestamp_ms):
        import cv2
        h,w=rgb.shape[:2]
        scale=min(WIDTH/w,HEIGHT/h)/1.25
        tx,ty=(WIDTH-w*scale)/2,(HEIGHT-h*scale)/2
        affine=np.array([[scale,0,tx],[0,scale,ty]],dtype=np.float32)
        image=cv2.warpAffine(rgb,affine,(WIDTH,HEIGHT)).astype(np.float32)
        image=(image-MEAN)/STD
        pose=np.asarray(self.backend.run(np.ascontiguousarray(image.transpose(2,0,1)[None]))).reshape(26,3)
        body=[None]*33
        for source,target in HALPE_TO_BODY.items():
            x,y,score=(float(value) for value in pose[source])
            if np.isfinite([x,y,score]).all():
                # SimCC exposes a single confidence rather than separate visibility/presence.
                body[target]=[(x-tx)/(scale*w),(y-ty)/(scale*h),score,score]
        return [body]

    def close(self):
        self.backend.close()
