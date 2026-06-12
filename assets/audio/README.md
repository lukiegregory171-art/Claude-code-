# Background audio tracks

Drop royalty-free music tracks (`.mp3`, `.wav`, `.m4a`, or `.aac`) in this
folder. `modules/assemble.py` picks one at random for each video, loops it to
cover the full ~64s runtime, and mixes it under the clip audio.

If this folder is empty, `final.mp4` is produced without background music
(clip audio only).

Good sources for royalty-free / no-copyright tracks:
- YouTube Audio Library (https://www.youtube.com/audiolibrary)
- Pixabay Music (https://pixabay.com/music/)
- Free Music Archive (https://freemusicarchive.org/)

Always check the license terms of any track before using it commercially.
