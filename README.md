# face-movie

Project is in very early development.

Inspired by Google Picasa's Face Movie function and [andrewdcampbell's face-movie Repo](https://github.com/andrewdcampbell/face-movie).

## Additional inspirations

https://github.com/deepinsight/insightface
https://github.com/deepinsight/insightface/tree/master/python-package
https://insightface.ai/projects
https://insightface.ai/retinaface
https://ai.google.dev/edge/mediapipe/solutions/vision/face_landmarker/python?hl=en
    https://github.com/google-ai-edge/mediapipe-samples/blob/main/examples/face_landmarker/python/%5BMediaPipe_Python_Tasks%5D_Face_Landmarker.ipynb



## Structure (draft)

### Main components
* List of tuples (images and optional[coordinates to face regions]).
* Detect face regions, if not already provided.
* Details and some image manipulations:
    * Determine target resolution (and aspect ration)
    * Determin main face size (from the prodided images?)
    * Crop the faces from the images, if they are too big.
    * Resize faces to match main face size.
* Resize images to match



### Optional components
* Image filter (that can lead to drops from the initial images list):
    * Detect if face is frontal
    * Detect if image is sharp or blurry

# Misc
Images in this repo are taken from commons.wikimedia.org (2026-02-15).