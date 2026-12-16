import inspect

from moviepy import ImageClip


def inspect_moviepy():
    print("Inspecting ImageClip in moviepy...")

    methods = [a for a in dir(ImageClip) if not a.startswith("_")]
    duration_methods = [a for a in methods if "duration" in a]
    start_methods = [a for a in methods if "start" in a]
    crossfade_methods = [a for a in methods if "crossfade" in a]

    print(f"Duration related: {duration_methods}")
    print(f"Start related: {start_methods}")
    print(f"Crossfade related: {crossfade_methods}")

    try:
        sig = inspect.signature(ImageClip.__init__)
        print(f"ImageClip init signature: {sig}")
    except Exception as e:
        print(f"Could not get signature: {e}")


if __name__ == "__main__":
    inspect_moviepy()
