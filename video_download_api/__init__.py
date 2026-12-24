"""A video download API to run yourself: send a link, get the file. YouTube, Shorts, TikTok, Instagram, Facebook, X, Vimeo
and the other sites yt-dlp reads. Start it with `video-download-api`, or put `app()` behind a server of your own."""

from .server import Settings, app

__version__ = "0.1.2"
__all__ = ["Settings", "app", "__version__"]
