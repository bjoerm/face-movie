import moviepy

print(f"Moviepy version: {moviepy.__version__}")
try:
    import moviepy.video.fx as vfx

    print(f"vfx attributes: {[a for a in dir(vfx) if 'fade' in a.lower()]}")
except ImportError:
    print("Could not import moviepy.video.fx")

try:
    from moviepy import vfx

    print(f"moviepy.vfx attributes: {[a for a in dir(vfx) if 'fade' in a.lower()]}")
except ImportError:
    print("Could not import moviepy.vfx")
