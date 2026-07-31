from maix import camera, display, image, nn, app, comm
import struct, os

report_on = True
APP_CMD_DETECT_RES = 0x02

# Use a 16:9 camera frame to include both ends of the rail. Run the square
# 224x224 model on two overlapping square windows so the full wide frame is not
# squeezed into one model input, which would make the steel ball much smaller.
CAMERA_W = 640
CAMERA_H = 360
TILE_SIZE = 360
TILE_XS = (0, CAMERA_W - TILE_SIZE)
TILE_SPLIT_X = CAMERA_W // 2
DISPLAY_W = 320
DISPLAY_H = 180

# The previous 320x180 yellow box was x=0, y=82, w=280, h=29.
# Keep the same physical region after switching the camera to 640x360.
ROI_X = 0
ROI_Y = 164
ROI_W = 560
ROI_H = 58


def encode_objs(objs):
    '''
        encode objs info to bytes body for protocol
        2B x(LE) + 2B y(LE) + 2B w(LE) + 2B h(LE) + 2B idx + 4B score(float) ...
    '''
    body = b''
    for x, y, w, h, class_id, score in objs:
        body += struct.pack("<hhHHHf", x, y, w, h, class_id, score)
    return body


model_path = "model_298233.mud"
if not os.path.exists(model_path):
    model_path = "/root/models/model_298233.mud"
# Two crops are submitted for each camera frame, so disable dual buffering to
# keep every returned result matched to the crop that produced it.
detector = nn.YOLOv5(model=model_path, dual_buff=False)

cam = camera.Camera(CAMERA_W, CAMERA_H, detector.input_format())
dis = display.Display(DISPLAY_W, DISPLAY_H)

p = comm.CommProtocol(buff_size=1024)

while not app.need_exit():
    img = cam.read()
    objs = []

    # The two 360x360 windows overlap by 80 pixels. Assign detections by their
    # global centre at x=320 so an object in the overlap is reported only once.
    for tile_index, tile_x in enumerate(TILE_XS):
        tile = img.crop(tile_x, 0, TILE_SIZE, TILE_SIZE)
        tile_objs = detector.detect(tile, conf_th=0.4, iou_th=0.45)

        for obj in tile_objs:
            x = tile_x + obj.x
            center_x = x + obj.w // 2
            if tile_index == 0 and center_x >= TILE_SPLIT_X:
                continue
            if tile_index == 1 and center_x < TILE_SPLIT_X:
                continue
            objs.append((x, obj.y, obj.w, obj.h, obj.class_id, obj.score))

    # Only publish detections whose box centre is inside the previous yellow
    # ROI. Objects elsewhere remain invisible to the controller and are not
    # drawn as valid detections.
    filtered_objs = []
    for obj in objs:
        x, y, w, h, class_id, score = obj
        center_x = x + w // 2
        center_y = y + h // 2
        if (
            ROI_X <= center_x < ROI_X + ROI_W
            and ROI_Y <= center_y < ROI_Y + ROI_H
        ):
            filtered_objs.append(obj)
    # Keep only the highest-confidence target inside the ROI.
    objs = [max(filtered_objs, key=lambda obj: obj[5])] if filtered_objs else []

    if len(objs) > 0 and report_on:
        body = encode_objs(objs)
        p.report(APP_CMD_DETECT_RES, body)

    for x, y, w, h, class_id, score in objs:
        img.draw_rect(x, y, w, h, color=image.COLOR_RED)
        msg = f'{detector.labels[class_id]}: {score:.2f}'
        img.draw_string(x, max(0, y - 12), msg, color=image.COLOR_RED)

    img.draw_rect(
        ROI_X, ROI_Y, ROI_W, ROI_H, image.COLOR_YELLOW, thickness=2
    )
    preview = img.resize(DISPLAY_W, DISPLAY_H)
    dis.show(preview)
