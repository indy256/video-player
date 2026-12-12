# Video Player

A single-window C++17 / Qt Widgets video player with a dark interface, aspect-ratio-preserving video, audio, keyboard play/pause and replay, volume control, fullscreen, and a seek slider. Open a local file or drop it onto the window.

Choose **Register file types** in the right-click menu to add this installation to **Open With** for MP4, MKV, AVI, MOV, WebM, M4V, WMV, MPEG/MPG, TS/M2TS, and OGV. Windows also lists Video Player in **Settings > Apps > Default apps**, using per-user registration without administrator access. Choose defaults through your operating system; registration preserves existing defaults. Register again if you move the application.

Windows registers the executable you launch. On Linux, registration creates a user desktop entry and icon pointing to the AppImage or executable. On macOS, run the installed `VideoPlayer.app`; videos opened from Finder or dropped onto its Dock icon open in the player. To set a macOS default, select a video in Finder, open **Get Info > Open with**, choose VideoPlayer, and click **Change All**.

Right-click for playback, seeking, audio and subtitle selection and cycling, volume steps, gamma reset, fullscreen, and **Update to latest version**. Keyboard shortcuts appear beside their commands. Updating downloads the matching asset from the latest GitHub release, verifies its size and SHA-256 checksum, replaces the app, and restarts with the current video at its saved position. Downloads can be canceled before installation. The application folder must be writable. Windows and Linux replace the standalone executable you launched. Windows also supports updating from an older portable launcher. If you use an older Linux AppImage, download the standalone Linux release once to switch formats. macOS requires the installed `VideoPlayer.app`. Diagnostic logs remain in a `.video-player-update-*` folder beside the app; macOS also retains the previous bundle there.

Video decoding, demuxing, seeking, and audio synchronization use **Qt Multimedia's FFmpeg backend**. The app explicitly selects this backend and does not launch the FFmpeg command-line program. Optional keyframe seeking reads existing container seek tables through the same FFmpeg 7 libraries. See [Qt's backend documentation](https://doc.qt.io/qt-6/qtmultimedia-index.html).

GPU video uses an embedded `QQuickView`, avoiding `QQuickWidget`'s extra composition
pass and allowing Qt's threaded render loop. Gamma, fullscreen overlays, mouse
controls, keyboard shortcuts, and file drops use the same player controls. If GPU
rendering fails, playback switches to the existing widget and CPU gamma fallback.

On Qualcomm GPUs, Windows Qt source builds and the experimental backend use FFmpeg's
native AV1 surface pool and synchronize decoder-surface copies to prevent green frames
during playback and seeking. Hardware decoding stays enabled; stock Qt kits require
one of these patched backends. To check colors, set
`VIDEO_PLAYER_AV1_EXAMPLE` to an AV1 file and run `player_tests av1Playback -platform windows`.
Set `VIDEO_PLAYER_AV1_PLAY_MS=2000` to play for two seconds before comparing colors.
Set `VIDEO_PLAYER_SEEK_EXAMPLE` to a local video with a seek table
and run `player_tests hardwareSeekingMovieExample -platform windows` to check
displayed pixels during arrow and timeline seeks, including fullscreen and gamma.
When testing the experimental backend from `build`, set `QT_PLUGIN_PATH` to that directory.

## Build and run on this machine

Only one player runs per user. Opening another video through the executable sends its absolute path to the existing player and brings that window forward. Launching without a filename brings the existing player forward. The previous video's position is saved when switching files.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\build.ps1 -Test
.\dist\VideoPlayer.exe
# Or open a file immediately:
.\dist\VideoPlayer.exe "C:\Videos\movie.mp4"
```

The script builds Qt 6.11.2 and FFmpeg with dav1d software AV1 decoding from source the first time and caches the static kit under `.qt-static`. It uses Visual Studio C++ Build Tools and the Windows SDK by default. Install Python 3.12+, CMake, Ninja, and MSYS2. Install Meson with `python -m pip install meson==1.10.0`. In the MSYS2 shell, run `pacman -S --needed make pkgconf`. On x64, also install `mingw-w64-ucrt-x86_64-nasm`. The script uses `C:\msys64` by default. For another MSYS2 location, set `MSYS2_BASH` to its `usr\bin\bash.exe` and append its `ucrt64\bin` to `PATH` on x64.

Use `-ToolsRoot` for CMake and Ninja installed outside `C:\Qt\Tools` and `-Jobs` to set build parallelism. `-QtRoot` reuses a static MSVC kit with its FFmpeg SDK under `ffmpeg`. `-Portable` selects the release filename `dist/vp-windows-<arch>.exe`. The executable can be moved and run by itself. For development, Qt Creator can also open `CMakeLists.txt` with a compatible shared Qt 6.5+ kit including Widgets, Multimedia, Quick, QML, Shader Tools, and Test.

Tests use `ffmpeg` on PATH to generate test clips. The Windows portable test uses either `libaom-av1` or `libsvtav1` to generate its AV1 fixture. The tests exercise decoding, seeking and frame timestamps, pause/resume while scrubbing, replay, invalid media, and recovery using the offscreen Qt platform and CPU fallback. CI also runs `gpuGammaPlayback` on each desktop backend (under Xvfb on Linux) to check shader pixels, paused updates, seeking, fullscreen, and runtime fallback.

To check subtitle cycling on a local file with at least two embedded subtitle tracks, set `VIDEO_PLAYER_SUBTITLE_CYCLING_EXAMPLE` to its path and run `build/player_tests.exe subtitleCyclingExample -platform windows` with the Qt DLL directory on PATH. This checks video-frame timing and audio continuity while cycling. Set `VIDEO_PLAYER_SUBTITLE_CYCLING_GAMMA=16` to also exercise gamma correction at 1.6.

### Ubuntu 24.04 x64

Install the build tools and desktop library headers used by the CI build.

```sh
sudo apt-get update
sudo apt-get install -y build-essential ca-certificates cmake curl git meson nasm ninja-build pkg-config python3 \
  libgl-dev libegl-dev libx11-xcb-dev libxcb-cursor-dev libxcb-icccm4-dev libxcb-image0-dev \
  libxcb-keysyms1-dev libxcb-randr0-dev libxcb-render-util0-dev libxcb-shape0-dev libxcb-shm0-dev \
  libxcb-sync-dev libxcb-xfixes0-dev libxcb-xinerama0-dev libxcb-xkb-dev libxkbcommon-x11-dev \
  libfontconfig1-dev libfreetype6-dev libdbus-1-dev libpulse-dev libva-dev libdrm-dev libssl-dev \
  libudev-dev libxext-dev libxrandr-dev zlib1g-dev

python3 scripts/build-qt-lto.py --version 6.8.3 --static --no-qt-lto \
  --work build/qt-work --install .qt-static --parallel 2
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF \
  -DVIDEO_PLAYER_STATIC_LINUX=ON -DCMAKE_PREFIX_PATH="$PWD/.qt-static" \
  -DFFMPEG_DIR="$PWD/.qt-static/ffmpeg"
cmake --build build --parallel 2
./build/VideoPlayer /path/to/movie.mp4
```

To run the playback suite, install `ffmpeg`, configure with `-DBUILD_TESTING=ON`, rebuild, and run `ctest --test-dir build --output-on-failure`.

## GitHub builds

`.github/workflows/build.yml` runs on pushes, pull requests, and manual dispatch. It builds and tests Linux x64, Windows x64/ARM64, and macOS ARM64, then uploads standalone Linux and Windows executables and a macOS DMG. Pushing a `v*` tag also creates or updates a GitHub release after all builds pass.

The Linux and Windows executables link in Qt, FFmpeg, their required plugins, and the compiler runtime. On Ubuntu 24.04 or a compatible newer system, run `chmod +x vp-linux-x64` and launch `./vp-linux-x64`. The Linux executable uses the system's glibc, X11 or XWayland, graphics and audio libraries, and drivers. On Windows, launch the `.exe` directly. You can delete `%LOCALAPPDATA%\VideoPlayer\Runtime` after closing all instances of an older build that used it. macOS ships a self-contained `.app` inside a DMG.

CI inspects the Linux and Windows binaries for shared Qt, FFmpeg, and compiler runtime imports and runs software playback of MPEG-4 and AV1 from isolated directories. `VideoPlayer --runtime-check <video>` exits with zero after receiving a video frame and nonzero on failure. The test-only FFmpeg command-line executable generates fixtures.

For deployment, configure with `-DVIDEO_PLAYER_DEPLOY=ON`, build, then run `cmake --install build --prefix package`. With `VIDEO_PLAYER_STATIC_LINUX` or `VIDEO_PLAYER_STATIC_WINDOWS` enabled, this installs the single executable under `bin`.

Release and MinSizeRel builds enable link-time optimization (LTO), optimize for size, and discard unused code and data. Windows MSVC also folds identical code; GNU-linked executables are stripped. Debug builds retain their normal settings. Configure with `-DVIDEO_PLAYER_OPTIMIZE_SIZE=OFF` to disable these application optimizations.

The source build compiles Qt Base, Shader Tools, SVG, Declarative (QML/Quick), and Multimedia from checksum-pinned sources with size optimization. Linux and Windows cache static Qt machine code and build static FFmpeg with dav1d from checksum-pinned sources. macOS builds Qt with LTO and uses FFmpeg from the matching Qt kit. The source build checks Qt's LTCG feature and compiler flags and records them in `lto-build.json`. CI caches the result by Qt version, architecture, compiler/SDK identity, and build scripts. See [Qt's configure options](https://doc.qt.io/qt-6/configure-options.html) and [building Qt Multimedia](https://doc.qt.io/qt-6/qtmultimedia-building-from-source.html).

## Resize diagnostic

Run `build/player_tests.exe resizeDiagnostics -platform windows` with `VIDEO_PLAYER_RESIZE_BENCHMARK=1` and the Qt/MinGW DLL directories on PATH. This opt-in diagnostic repeats 60 growing and shrinking window sizes with no video, paused video, playing video, background erasing disabled, and the video surface hidden. It records time in resize calls, native video-window events, and background erasing. It opens a test window and generates its own clip.

Repeated local measurements with the default Direct3D presentation: playing video took 1098–1109 ms to grow and 1847–1873 ms to shrink. Empty windows took 447–453 ms to grow. Background erasing consumed only about 4–5 ms during playing-video runs; disabling it did not materially improve resizing. Shrinking was slower than growing, so this test does not establish an enlargement-specific defect.

For comparison, run the same diagnostic with `QT_D3D_NO_FLIP=1`. This selects Qt's legacy Direct3D swap-chain model for that process. Playing-video runs dropped to 826–849 ms growing and 898–909 ms shrinking. This implicates native presentation behavior, but does not individually isolate buffer allocation from GPU waits. The setting was tested only; the app's presentation configuration remains unchanged.

Paused-only follow-up: set `VIDEO_PLAYER_RESIZE_PAUSED_ONLY=1` alongside the diagnostic flag. With zero new video frames and zero playback-position change, default presentation took 883–885 ms growing and 1385–1434 ms shrinking. Legacy presentation took 784–823 ms growing and 828–841 ms shrinking. Hiding the paused video reduced growth to 408–422 ms. This confirms the overhead persists when presenting a static frame; the legacy mode only partly helps enlargement.

## Startup diagnostic

An optional Windows [early GPU downscaling backend](prototypes/early-gpu-scale/README.md)
resizes decoded frames before Qt's texture copies. It is experimental and
disabled in normal builds; its documentation records the tested configurations
and their startup and seeking measurements.

Opening a video prepares its first frame while paused, with the black video surface visible so GPU initialization can run alongside decoding. Playback and audio start once that frame is ready. This prevents the playback clock from running ahead during initialization and making the renderer catch up through overdue frames. A pause request during loading keeps the prepared frame paused.

AV1 seeks prepare the target frame before restarting the playback clock, including when using the arrow keys. For other codecs, timeline seeks and arrow-key skips to indexed keyframes give the frame up to 120 ms to arrive during playback with audio. Precise arrow-key skips keep the clock running for those codecs. Further seeks replace the pending target, and pressing pause while waiting cancels the automatic resume. Seeking during an ordinary pause keeps the new frame paused. Audio-only files and seeks to the exact end do not wait for a video frame.

On Windows, a separate stream of digital silence keeps the audio output device active during playback and brief seek preparation pauses. This avoids reopening the Bluetooth output when Qt resets its media audio sink on each seek, which can clip the first sound on devices such as AirPods. The silent stream follows the selected output device and is released after two seconds of paused playback, immediately on stop, or when the player closes. Embedded and external audio use the same workaround. The bundled Windows Qt 6.11 backend also lets up to 110 ms of queued audio finish while it prepares the first samples at the new position.

The bundled FFmpeg backend reads preceding audio near indexed keyframes in Matroska and AVI files and in MP4 files with Opus audio. This recovers audio blocks spanning Matroska cues, compressed audio split across AVI chunks, and Opus decoder state at the requested position. AVI keyframe mode uses the native video index even when Xvid packets omit presentation timestamps. Set `VIDEO_PLAYER_LACED_AUDIO_EXAMPLE` or `VIDEO_PLAYER_AVI_AUDIO_EXAMPLE` to a file with continuous audio and run `player_tests lacedAudioSeekExample` or `player_tests aviAudioSeekExample` to check sample coverage across eight timeline jumps. Set `VIDEO_PLAYER_OPUS_SEEK_EXAMPLE` to a local MP4 with Opus audio and run `player_tests opusAudioSeekExample` to compare the first audio samples after a seek with continuous playback.

Some formats, including MPEG program streams, deliver a frame beyond the requested timestamp. When playback is waiting for video and the backend lands past the target, the player waits up to one second for a precise match, then accepts the available frame. A new seek restarts that wait, and pausing during it keeps playback paused.

The opt-in `startupDiagnostics` test records the first nine seconds without a warmup interval, using isolated settings and the regular player window. With the Qt DLL directory and test-only `ffmpeg` on PATH:

```powershell
$env:VIDEO_PLAYER_STARTUP_EXAMPLE = 'C:/Videos/4k60.mp4'
$env:VIDEO_PLAYER_STARTUP_REPORT = 'C:/projects/video-player/build/startup.json'
./build/player_tests.exe startupDiagnostics -platform windows
```

The JSON records frame arrivals and timestamps, Qt Quick render passes, media state changes, and UI timer callbacks from the file-open request. Set `VIDEO_PLAYER_STARTUP_ZERO=1` to start at zero instead of the normal midpoint, or `VIDEO_PLAYER_STARTUP_GAMMA=16` to test gamma 1.6. Set `VIDEO_PLAYER_SEEK_DIAGNOSTIC_MS=900000` to seek to 15 minutes three seconds after opening and record the recovery. Render passes measure submitted work rather than physical display refreshes; frame arrivals alone can count bursts that never appear individually on screen.

## Controls

Press `A` (Shift+A) to select embedded audio or an audio file in the video's directory whose name starts with the video's name without its extension. For example, `movie.ENG.ac3` accompanies `movie.avi`. Matching is case-insensitive; supported extensions include AC3, EAC3, DTS, AAC, M4A, MKA, MP3, FLAC, WAV, OGG, and Opus (decoding depends on FFmpeg support). External audio follows playback, seeking, and volume. Selecting an embedded track switches back; opening another video clears the external selection. Audio files are assumed to start at the same time as the video.

Volume is shared across all videos and remembered after restarting the app (initially 70%). Opening another video keeps the current volume; older per-video volume settings are ignored. Gamma is saved separately for each video's canonical file path, including neutral gamma, and restored when reopening it. New videos use gamma 1.0.

The gamma slider adjusts video midtones from 0.1 to 4.0: values above 1.0 lighten the picture and values below 1.0 darken it. Double-click the slider to reset it to 1.0 (unchanged). Changes apply immediately, including while paused, and the slider is available with the fullscreen controls. Gamma does not alter video files. At 1.0, video output bypasses the filter entirely. Gamma runs in a GPU shader through Qt Quick on supported desktops, with the effect layer bypassed at gamma 1.0. Headless/software rendering or a renderer/shader failure uses the existing CPU filter automatically. Set `VIDEO_PLAYER_CPU_GAMMA=1` to force that fallback for diagnostics. Gamma is applied to the displayed RGB image; HDR color fidelity with non-neutral gamma has not been validated. An optional [GPU gamma benchmark](prototypes/gpu-gamma/README.md) compares the shader with the CPU filter.

Playback position is saved per file when you close the app (including Escape) or open another video. Videos without a saved position start at the midpoint once their duration is known. Reopening a video resumes from its saved position, including a saved position of zero. Finished videos restart from the beginning. Seeking backward after playback finishes or the timeline reaches the end automatically resumes playback; seeking during an ordinary pause keeps playback paused. Positions are stored in the current user's Qt settings.

Enable **Keyframe seeking** in the right-click menu to snap timeline clicks and drags to the preceding indexed video keyframe. Movements within the same keyframe interval during a drag avoid repeated seeks, and release keeps the selected keyframe without an additional precise seek. Play/pause state is preserved. This global preference is remembered across restarts; Left/Right and Shift+Left/Right also use keyframes: backward skips snap to the preceding indexed keyframe and forward skips snap to the following indexed keyframe around the requested 3- or 30-second target. Start/end boundaries, forward targets beyond the last indexed keyframe, and saved playback positions retain precise seeking. The first use for each opened file reads its existing Matroska/WebM, MP4/MOV, or AVI seek table in the background, with an 8 MiB read limit and a two-second cancellation deadline. Sparse tables may offer fewer keyframe positions. Files without a usable table, or exceeding the budget, use precise seeking without a full-file scan. Precise seeking also remains available while the table loads. Indexing uses Qt's bundled FFmpeg 7 runtime; other runtime versions fall back to precise seeking. Building downloads checksum-verified FFmpeg public headers through CMake; no additional runtime executable is required.

Press `S` (Shift+S) to choose an embedded subtitle track or any `.srt` file beside the current video, or choose Off. Embedded captions use a separate subtitle reader synchronized to playback, so changing them keeps the audio and video streams running. External subtitles support UTF-8 and BOM-marked UTF-16, multiline cues, and overlapping cues. They follow playback and seeking and can be changed while paused. Audio and subtitle selections (including external files and subtitles Off) are remembered separately for each video and restored when it is reopened. If a saved track or external file is unavailable, the player keeps its default selection.

In either track popup, click a checkbox (or press Space on the highlighted item) to include or skip that item when cycling. Click its name or press Enter to select it; the current track is bold. Lowercase `a` and `s` cycle through checked audio and subtitle items in menu order, wrapping at the end. Every item, including subtitles Off, starts checked for a new video. Checkbox choices are saved per video and restored when it is reopened, including after restarting the app. With no items checked, cycling leaves playback unchanged.

| Control | Action |
| --- | --- |
| Right-click → Open video / O | Choose a local file |
| Space | Play or pause |
| A (Shift+A) | Choose an embedded audio track or a matching audio file beside the video |
| S (Shift+S) | Choose embedded subtitles or an `.srt` file in the video's folder; select Off to hide subtitles |
| a / s | Cycle through checked audio / subtitle items |
| Left-click video | After release, play or pause once the system double-click interval expires, only if no drag occurred |
| Double-click video | Toggle fullscreen without briefly pausing or resuming playback |
| Click and drag video or empty background | Move the window in normal windowed mode without changing playback |
| Timeline | Click or drag to seek immediately; playback resumes when the requested frame is ready |
| Right-click → Keyframe seeking | Toggle faster timeline and arrow seeking through keyframes; remembered across restarts |
| Left / Right | Skip backward / forward 3 seconds |
| 0–9 | Jump to 0%, 10%, …, 90% of the video. Press 5 for the midpoint. |
| Shift+Left / Shift+Right | Skip backward / forward 30 seconds |
| Volume slider | Adjust audio; set to zero to silence |
| Gamma slider | Adjust midtones; double-click to reset to 1.0 |
| W / E | Decrease / increase gamma by 0.1 (range 0.1–4.0) |
| Mouse wheel / Up / Down | Adjust volume in 1% steps between 0 and 5%, and 5% steps above 5%, including fullscreen |
| Enter / F / F11 | Toggle fullscreen (move the mouse into the bottom controls area to reveal the sliders) |
| L / Folder button beside Gamma | Show/hide videos in the current folder to the right of the video; click a thumbnail or filename to play it |
| Folder list selection / Right-click anywhere → Save videos to... | Click the right side of an item outside its filename to toggle its top-right checkbox; click its thumbnail or filename to play. Copy checked videos to a chosen folder; with none checked, copies the right-clicked list item or the current video. Existing files are kept and copy failures are reported. |
| Escape | Close the app |
| Fullscreen top-right corner | Reveal the close cross; click to exit (hides when the pointer leaves) |

During dragging, each movement seeks immediately and playback resumes from the latest selected position once its frame is ready. Releasing does not seek again or change whether playback should resume. Seeking is disabled for media that does not support it. Format support depends on the installed FFmpeg build. Errors appear in the video area. The whole video fits inside the window without cropping or stretching, with black bars when needed, including fullscreen. The bottom contains the seek, volume, gamma, and sound offset sliders with readouts.

The audio offset slider adjusts embedded and external audio in 50 ms steps. Positive values advance the sound and negative values delay it, by up to one second in either direction. Double-click to reset the readout to **Audio in sync**. The player keeps the adjustment when you seek, pause, open another video, or restart the app.

To test GPU gamma on Windows, put the Qt DLL directory on PATH and run `build/player_tests.exe gpuGammaPlayback -platform windows`. Optionally set `VIDEO_PLAYER_GPU_GAMMA_EXAMPLE` to a local video at least four seconds long, for example a 4K H.264 clip. The test uses isolated settings and also checks recovery to the CPU renderer after a simulated shader failure.

The bottom bar's GPU button switches video decoding at the current position and appears grey in CPU mode. The player saves the choice for all videos and restores it on launch. CPU mode uses software decoding. GPU mode starts with software decoding while preparing hardware decoding when supported. Drawing uses the renderer available on the system. Switching the decoder requires the patched FFmpeg plugin from the release Qt build.
