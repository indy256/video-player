"""Build the player's optimized Qt modules from checksum-pinned sources.

Requires Python 3.12+, CMake, Ninja, and a native C/C++ toolchain on PATH.
The Qt video decoder patches also require Git.
Shared builds use the seed kit's FFmpeg binaries. Static Windows and Linux builds
compile FFmpeg and dav1d from source and install them alongside the new Qt kit.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile

SCRIPTS = Path(__file__).resolve().parent
FFMPEG = {
    "6.8.3": ("7.1", "7ddad2d992bd250a6c56053c26029f7e728bebf0f37f80cf3f8a0e6ec706431a"),
    "6.10.3": ("7.1.3", "e0b04c4b43d7e6d67cb6710334fb513adf13ac860532f30e1d0ac4c231f232fb"),
    "6.11.2": ("7.1.5", "e3963a50831c985933e1a625ed566ec4c7adb5c012c34fa9f84438e1d61bdacc"),
}
FFMPEG_COMPONENTS = {"avcodec": 61, "avformat": 61, "avutil": 59, "swresample": 5, "swscale": 8}
DAV1D_VERSION = "1.5.5"
DAV1D_SHA256 = "ca96b1d0ba3f01f55de7231d775892b64994ba061aaeeaaa4f662a390b3abf9e"


def run(*args, cwd=None, capture=False):
    print("+", " ".join(map(str, args)), flush=True)
    return subprocess.run(list(map(str, args)), cwd=cwd, check=True,
                          text=True, stdout=subprocess.PIPE if capture else None).stdout


def source(work, name, url, checksum, dirname, fallback_url=None):
    archive = work / name
    partial = work / (name + ".part")
    candidate = archive if archive.exists() else partial
    try:
        if candidate == partial:
            try:
                run("curl", "-fL", "--retry", "3", url, "-o", partial)
            except subprocess.CalledProcessError:
                if fallback_url is None:
                    raise
                run("curl", "-fL", "--retry", "3", fallback_url, "-o", partial)
        with candidate.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != checksum:
                raise RuntimeError(f"Source checksum mismatch: {candidate}")
        if candidate == partial:
            partial.replace(archive)
    finally:
        partial.unlink(missing_ok=True)
    dest = work / "src"
    result = dest / dirname
    if not (result / ".extracted").exists():
        dest.mkdir(parents=True, exist_ok=True)
        with tarfile.open(archive) as tar:
            tar.extractall(dest, filter="data")
        (result / ".extracted").touch()
    return result


def ffmpeg_source(args):
    version, checksum = FFMPEG[args.version]
    return source(args.work, f"ffmpeg-{version}.tar.gz",
                  f"https://codeload.github.com/FFmpeg/FFmpeg/tar.gz/refs/tags/n{version}",
                  checksum, f"FFmpeg-n{version}")


def ffmpeg_sdk(args):
    """Pair Qt's FFmpeg binaries with the matching upstream public headers.

    Windows kits omit import libraries; recreate those from the DLL exports.
    All supported targets (x64/ARM64) are little-endian with unaligned access.
    No FFmpeg implementation code is compiled or changed here.
    """
    version = FFMPEG[args.version][0]
    src = ffmpeg_source(args)
    sdk = args.work / "ffmpeg-sdk"
    for part in ("include", "lib", "bin"):
        (sdk / part).mkdir(parents=True, exist_ok=True)
    for component, major in FFMPEG_COMPONENTS.items():
        headers = sdk / "include" / f"lib{component}"
        headers.mkdir(exist_ok=True)
        for header in (src / f"lib{component}").glob("*.h"):
            shutil.copy2(header, headers / header.name)
        if sys.platform == "win32":
            dll = args.seed / "bin" / f"{component}-{major}.dll"
            shutil.copy2(dll, sdk / "bin" / dll.name)
            definition = sdk / "lib" / f"{component}.def"
            if args.toolchain == "msvc":
                exports = run("dumpbin", "/EXPORTS", dll, capture=True)
                symbols = re.findall(r"^\s*\d+\s+[0-9A-F]+\s+[0-9A-F]+\s+(\w+)\s*$", exports, re.M)
                if not symbols:
                    raise RuntimeError(f"No exports found in {dll}")
                definition.write_text(f"LIBRARY {dll.name}\nEXPORTS\n" + "\n".join(symbols) + "\n")
                run("lib", "/NOLOGO", f"/DEF:{definition}", f"/MACHINE:{args.arch}",
                    f"/OUT:{sdk / 'lib' / (component + '.lib')}")
            else:
                exports = run("gendef", "-", dll, capture=True)
                definition.write_text(exports)
                run("dlltool", "-d", definition, "-l", sdk / "lib" / f"lib{component}.dll.a")
        else:
            pattern = f"lib{component}*.dylib" if sys.platform == "darwin" else f"lib{component}.so*"
            libraries = list((args.seed / "lib").glob(pattern))
            if not libraries:
                raise RuntimeError(f"Missing FFmpeg library: {pattern}")
            for library in libraries:
                target = sdk / "lib" / library.name
                if target.is_symlink():
                    target.unlink()
                shutil.copy2(library, target, follow_symlinks=False)
            suffix = ".dylib" if sys.platform == "darwin" else ".so"
            link = sdk / "lib" / f"lib{component}{suffix}"
            if not link.exists():
                target = sorted(p.name for p in libraries if not p.is_symlink())[0]
                link.symlink_to(target)
            if sys.platform.startswith("linux"):
                # Qt's FFmpeg binaries depend on Qt-built resolver stubs for
                # VAAPI/OpenSSL. FindFFmpeg discovers them through Libs in .pc
                # files, which the binary kit omits. Recover the dependencies
                # from ELF so Qt rebuilds these resolver libraries with LTO too.
                dynamic = run("readelf", "-d", link, capture=True)
                stubs = sorted(set(re.findall(r"\[lib(Qt6FFmpegStub-[\w-]+)\.so\.", dynamic)))
                pkgconfig = sdk / "lib/pkgconfig"
                pkgconfig.mkdir(exist_ok=True)
                (pkgconfig / f"lib{component}.pc").write_text(
                    f"Name: lib{component}\nDescription: Qt FFmpeg runtime\nVersion: {version}\n"
                    f"Libs: -l{component} " + " ".join(f"-l{stub}" for stub in stubs) + "\nLibs.private: \n")
    (sdk / "include/libavutil/avconfig.h").write_text(
        "#ifndef AVUTIL_AVCONFIG_H\n#define AVUTIL_AVCONFIG_H\n"
        "#define AV_HAVE_BIGENDIAN 0\n#define AV_HAVE_FAST_UNALIGNED 1\n#endif\n")
    return sdk


def build_dav1d(args, sdk):
    name = f"dav1d-{DAV1D_VERSION}"
    archive = f"{name}.tar.xz"
    src = source(args.work, archive, f"https://download.videolan.org/pub/videolan/dav1d/{DAV1D_VERSION}/{archive}",
                 DAV1D_SHA256, name)
    build = args.work / "dav1d-build"
    meson = (sys.executable, "-m", "mesonbuild.mesonmain")
    options = ["--prefix", sdk, "--libdir", "lib", "--default-library", "static", "--buildtype", "release",
               "-Denable_tools=false", "-Denable_tests=false"]
    if args.toolchain == "msvc":
        options.append("-Db_vscrt=mt")
        if args.arch == "arm64":
            options.append("-Denable_asm=false")
    if (build / "meson-private/coredata.dat").is_file():
        options.append("--reconfigure")
    run(*meson, "setup", build, src, *options)
    run("ninja", "-C", build, "-j", args.parallel, "install")
    if args.toolchain == "msvc":
        (sdk / "lib/libdav1d.a").replace(sdk / "lib/dav1d.lib")


def static_ffmpeg_sdk(args):
    src = ffmpeg_source(args)
    sdk = args.install / "ffmpeg"
    # Qt's FindFFmpeg resolves -ldav1d alongside the FFmpeg archives on Linux.
    dav1d = sdk if sys.platform == "linux" else args.work / "dav1d-sdk"
    build_dav1d(args, dav1d)
    build = args.work / "ffmpeg-static-build"
    build.mkdir(parents=True, exist_ok=True)
    options = ["--disable-shared", "--enable-static", "--disable-programs", "--disable-doc", "--disable-debug",
               "--disable-avdevice", "--disable-avfilter", "--disable-postproc", "--disable-autodetect",
               "--enable-zlib", "--enable-libdav1d"]
    if sys.platform == "linux":
        options += ["--enable-pic", "--enable-vaapi", "--enable-libdrm", "--enable-openssl"]
        pkg_config_path = str(dav1d / "lib/pkgconfig")
        if os.environ.get("PKG_CONFIG_PATH"):
            pkg_config_path += os.pathsep + os.environ["PKG_CONFIG_PATH"]
        run("env", f"PKG_CONFIG_PATH={pkg_config_path}", "sh", src / "configure",
            f"--prefix={sdk}", *options, cwd=build)
        run("make", "-j", args.parallel, f"REVISION={FFMPEG[args.version][0]}", "install", cwd=build)
        return sdk

    # Use the same prefixed zlib symbols as QtCore, which links this library in.
    shutil.copy2(args.install / "lib/Qt6BundledZLIB.lib", build / "zlib.lib")
    qt_headers = args.install / "include"
    zlib_cflags = " ".join(f"-I{path.as_posix()}" for path in (qt_headers / "QtZlib", qt_headers / "QtCore", qt_headers))
    options += ["--enable-d3d11va", "--enable-d3d12va", "--enable-dxva2", "--enable-schannel",
                "--enable-mediafoundation", "--pkg-config=pkgconf", "--disable-decoder=truemotion1",
                f"--extra-cflags={zlib_cflags} -DQT_STATIC", f"--extra-ldflags=-libpath:{build.as_posix()}"]
    arch = "aarch64" if args.arch == "arm64" else "x86_64"
    options += ["--toolchain=msvc", f"--arch={arch}"]
    required_tools = "make pkgconf nasm"
    if args.arch == "arm64":
        # Match the stock Windows ARM64 Qt build. Direct3D hardware decoders
        # are available with this configuration.
        required_tools = "make pkgconf"
        options += ["--disable-asm"]
    bash = os.environ.get("MSYS2_BASH", "bash")
    compiler = shutil.which("cl.exe")
    if compiler is None:
        raise RuntimeError("Put the MSVC toolchain on PATH before building FFmpeg")
    run(bash, "-c", r'''
        export PATH="$(cygpath -u "$1"):/usr/bin:$PATH"
        configure=$(cygpath -u "$2")
        prefix=$(cygpath -u "$3")
        jobs=$4
        required_tools=$5
        export PKG_CONFIG_PATH="$(cygpath -u "$6/lib/pkgconfig")"
        shift 6
        # Keep MSVC's CRT flag out of the assembler's argument list.
        export _CL_="${_CL_-} /MT"
        for tool in $required_tools; do
            if ! command -v "$tool" >/dev/null; then
                echo "FFmpeg needs $tool in the MSYS2 build environment" >&2
                exit 1
            fi
        done
        configured_args=$(sed -n 's/^FFMPEG_CONFIGURATION=//p' ffbuild/config.mak 2>/dev/null | tr -d "'")
        if ! grep -Fxq "SRC_PATH=${configure%/*}" ffbuild/config.mak 2>/dev/null ||
           [ "$configured_args" != "--prefix=$prefix $*" ]; then
            if ! sh "$configure" --prefix="$prefix" "$@"; then
                tail -n 60 ffbuild/config.log >&2
                exit 1
            fi
        fi
        # Use FFmpeg's release number even when the sources are under another Git checkout.
        export REVISION="$(cat "${configure%/*}/RELEASE")"
        make -j"$jobs" && make install
    ''', "ffmpeg-build", Path(compiler).parent, src / "configure", sdk,
        args.parallel, required_tools, dav1d, *options, cwd=build)
    lib = sdk / "lib"
    for component in FFMPEG_COMPONENTS:
        pc = lib / "pkgconfig" / f"lib{component}.pc"
        metadata = pc.read_text()
        # FFmpeg uses a .a suffix even when lib.exe creates the COFF archive.
        (lib / f"lib{component}.a").replace(lib / f"{component}.lib")
        # Qt's FindFFmpeg consumes the -l entries in Libs from this file.
        metadata = re.sub(r"(?<!\S)([\w-]+)\.lib(?=\s|$)", r"-l\1", metadata)
        pc.write_text(re.sub(r"(?<!\S)(?:-libpath:\S+|-l(?:z|zlib|dav1d))(?=\s|$)", "", metadata))
    # Keep the software decoder inside avcodec for consumers of the static SDK.
    combined = lib / "avcodec-merged.lib"
    run(Path(compiler).with_name("lib.exe"), "/NOLOGO", f"/OUT:{combined}", lib / "avcodec.lib",
        dav1d / "lib/dav1d.lib")
    combined.replace(lib / "avcodec.lib")
    return sdk


def patch_mingw(src):
    # GCC's LTO reader cannot consume MinGW bigobj COFF. Slim LTO objects
    # don't need bigobj. Guard Qt's inline-assembler macros across merged TUs.
    targets = src / "cmake/QtInternalTargets.cmake"
    targets.write_text(targets.read_text().replace(
        "target_compile_options(PlatformCommonInternal INTERFACE -Wa,-mbig-obj)",
        "# bigobj disabled for slim MinGW LTO objects"))
    simd = src / "src/corelib/global/qsimd_p.h"
    content = simd.read_text()
    if "qt_mingw_avx_macros" not in content:
        content = content.replace('".macro vmovapd args:vararg\\n"',
            '".ifndef qt_mingw_avx_macros\\n" " .set qt_mingw_avx_macros, 1\\n" ".macro vmovapd args:vararg\\n"')
        content = re.sub(r'("    vmovdqu64 \\\\args\\n"\s*"\.endm\\n")', r'\1 ".endif\\n"', content)
        simd.write_text(content)


def patch_video_decoder_handoff(src, version):
    if version not in ("6.8.3", "6.11.2"):
        return
    patch = SCRIPTS / f"qt-{version}-decoder-handoff.patch"
    applied = subprocess.run(["git", "apply", "--reverse", "--check", str(patch)],
                             cwd=src, capture_output=True)
    if applied.returncode:
        run("git", "apply", patch, cwd=src)
    header = SCRIPTS / "qt-video-decoder-handoff_p.h"
    target = src / "src/plugins/multimedia/ffmpeg/playbackengine/qffmpegvideodecoderhandoff_p.h"
    if not target.exists() or target.read_bytes() != header.read_bytes():
        shutil.copyfile(header, target)


def fix_d3d11(content):
    helper = """bool isQualcommDevice(ID3D11Device *device)
{
    ComPtr<IDXGIDevice> dxgiDevice;
    ComPtr<IDXGIAdapter> adapter;
    DXGI_ADAPTER_DESC description{};
    return SUCCEEDED(device->QueryInterface(IID_PPV_ARGS(dxgiDevice.GetAddressOf())))
        && SUCCEEDED(dxgiDevice->GetAdapter(adapter.GetAddressOf()))
        && SUCCEEDED(adapter->GetDesc(&description)) && description.VendorId == 0x4d4f4351;
}

"""
    anchor = "ComPtr<ID3D11Texture2D> copyTexture("
    if helper not in content:
        if content.count(anchor) != 1:
            raise RuntimeError("Unrecognized Qt D3D11 frame copy")
        content = content.replace(anchor, helper + anchor)
    # Replace the preambles too, so previously patched source trees upgrade cleanly.
    patches = (
        (r"(void D3D11TextureConverter::SetupDecoderTextures\(AVCodecContext \*s\)\n\{\n).*?"
         r"(    int ret = avcodec_get_hw_frames_parameters)", """    // Qualcomm needs FFmpeg's native AV1 surface pool.
    if (s->codec_id == AV_CODEC_ID_AV1) {
        const auto *context = reinterpret_cast<const AVHWDeviceContext *>(s->hw_device_ctx->data);
        const auto *device = static_cast<const AVD3D11VADeviceContext *>(context->hwctx);
        if (isQualcommDevice(device->device))
            return;
    }
"""),
        (r"(ComPtr<ID3D11Texture2D> copyTexture\(.*?poolIndex, nullptr\);\n).*?"
         r"(    return destTex;\n})", """
    // Finish the copy before seeking can reuse its source surface.
    if (isQualcommDevice(hwDevCtx->device)) {
        D3D11_QUERY_DESC queryDesc{D3D11_QUERY_EVENT, 0};
        ComPtr<ID3D11Query> done;
        if (SUCCEEDED(hwDevCtx->device->CreateQuery(&queryDesc, &done))) {
            hwDevCtx->device_context->End(done.Get());
            hwDevCtx->device_context->Flush();
            while (hwDevCtx->device_context->GetData(done.Get(), nullptr, 0, 0) == S_FALSE)
                Sleep(1);
        }
    }
"""),
    )
    for pattern, patch in patches:
        content, count = re.subn(pattern, lambda m: m[1] + patch + m[2], content, flags=re.S)
        if count != 1:
            raise RuntimeError("Unrecognized Qt D3D11 decoder implementation")
    return content


def fix_audio_seek(content):
    if '#include "matroskaaudiopreroll.h"' in content:
        return content
    position = "m_sessionCtx.posInLoopUs" if "m_sessionCtx.posInLoopUs" in content else "m_posInLoopUs"
    read = re.search(r"av_read_frame\(m_context, ([^;\n]+)\);", content)
    seek = "av_seek_frame(m_context, -1, seekPos.get(), AVSEEK_FLAG_BACKWARD)"
    if not read or content.count(seek) != 1:
        raise RuntimeError("Unrecognized Qt demuxer seek implementation")
    content = content.replace("#include <chrono>", '#include <chrono>\n#include "matroskaaudiopreroll.h"')
    target = f"toContextPosition({position}, m_context).get()"
    content = content.replace(read[0], f"readWithAudioPreroll(m_context, {read[1]}, {target}, *this);")
    return content.replace(seek,
        "seekWithAudioPreroll(m_context, seekPos.get(),\n"
        "            std::any_of(m_streams.begin(), m_streams.end(), [](const auto &entry) {\n"
        "                return entry.second.trackType == QPlatformMediaPlayer::AudioStream;\n            }), *this)")


def fix_windows_audio_sink_seek(content):
    signature = "void AudioRenderer::seekInternal()\n{"
    if signature not in content:
        return content  # Older Qt versions recreate the renderer when seeking.
    start = content.index(signature) + len(signature)
    end = content.index("\n}", start)
    return content[:start] + """
    // Keep a short WASAPI queue playing while the first new samples are prepared.
    const bool keepSink = m_sink && m_ioDevice && !m_deviceChanged
            && (m_sink->state() == QAudio::IdleState
                || (m_sink->state() == QAudio::ActiveState
                    && durationForBytes(m_sink->bufferSize() - m_sink->bytesFree())
                            <= DesiredBufferTime));
    if (!keepSink) {
        if (m_sink)
            m_sink->reset();
        m_ioDevice = nullptr;
    }
    m_firstFrameToSink = true;
    m_bufferLoadingInfo = {};
    m_audioFrameConverter.reset();
    m_bufferOutputResampler.reset();
    m_sessionCtx = {};""" + content[end:]


def patch_msvc_multimedia(src):
    # QPlaybackOptions' inline move operations can reference its shared-data
    # destructor from QtMultimediaQuick. Qt 6.10/6.11 omit the DLL export on
    # that specialization, causing LNK2001 when linking the shared QML module.
    header = src / "src/multimedia/playback/qplaybackoptions.h"
    if not header.exists():
        return  # QPlaybackOptions was introduced in Qt 6.10.
    original = "QT_DECLARE_QESDP_SPECIALIZATION_DTOR(QPlaybackOptionsPrivate)"
    exported = ("QT_DECLARE_QESDP_SPECIALIZATION_DTOR_WITH_EXPORT("
                "QPlaybackOptionsPrivate, Q_MULTIMEDIA_EXPORT)")
    content = header.read_text()
    if original not in content and exported not in content:
        raise RuntimeError("Unrecognized QPlaybackOptions destructor declaration")
    if original in content:
        header.write_text(content.replace(original, exported))


def prepare_build_environment(seed, install):
    # install-qt-action also exports runtime/import search paths. In particular,
    # LD_LIBRARY_PATH overrides build-tree RUNPATH, so qmlcachegen can load the
    # seed's QtQml instead of the QtQml it was built against and crash.
    for name in ("CMAKE_PREFIX_PATH", "Qt6_DIR", "QTDIR", "QT_ROOT_DIR", "QT_PLUGIN_PATH",
                 "QT_QPA_PLATFORM_PLUGIN_PATH", "QML_IMPORT_PATH", "QML2_IMPORT_PATH"):
        os.environ.pop(name, None)
    for name in ("PATH", "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH", "DYLD_FRAMEWORK_PATH",
                 "PKG_CONFIG_PATH"):
        if name in os.environ:
            paths = [p for p in os.environ[name].split(os.pathsep)
                     if p and (seed is None or not Path(p).resolve().is_relative_to(seed))]
            if paths:
                os.environ[name] = os.pathsep.join(paths)
            else:
                os.environ.pop(name)
    os.environ["PATH"] = os.pathsep.join(
        [str(install / "bin")] + ([os.environ["PATH"]] if os.environ.get("PATH") else []))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", choices=FFMPEG, default="6.11.2")
    parser.add_argument("--seed", type=Path, help="Qt kit supplying FFmpeg for a shared build")
    parser.add_argument("--static", action="store_true", help="Build Qt and FFmpeg statically on Windows or Linux")
    parser.add_argument("--no-qt-lto", action="store_true",
                        help="Compile static Qt to native machine code before linking the player")
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--install", type=Path, required=True)
    parser.add_argument("--parallel", type=int, default=2)
    parser.add_argument("--toolchain", choices=("msvc", "mingw", "native"), default="native")
    parser.add_argument("--arch", choices=("x64", "arm64"), default="x64")
    args = parser.parse_args()
    args.work, args.install = args.work.resolve(), args.install.resolve()
    if args.seed is not None:
        args.seed = args.seed.resolve()
    static_linux = args.static and sys.platform == "linux"
    static_windows = args.static and sys.platform == "win32"
    static_toolchains = {"win32": "msvc", "linux": "native"}
    if args.static and args.toolchain != static_toolchains.get(sys.platform):
        parser.error("Static builds require Windows with MSVC or a native Linux toolchain")
    if not args.static and args.seed is None:
        parser.error("Shared builds require --seed")
    if args.no_qt_lto and not args.static:
        parser.error("--no-qt-lto requires --static")
    if args.install == args.seed:
        parser.error("The installation must be separate from the seed kit")
    (args.install / "lto-build.json").unlink(missing_ok=True)
    directories = (args.work, args.install) if args.static else (args.work,)
    for directory in directories:
        exists = directory.exists()
        directory.mkdir(parents=True, exist_ok=True)
        if static_windows and not exists and shutil.which("compact.exe"):
            # NTFS compression keeps Qt's objects and precompiled headers
            # within the disk budget of a cold Windows source build.
            subprocess.run(["compact.exe", "/C", "/Q", str(directory)], check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    sdk = None if args.static else ffmpeg_sdk(args)
    prepare_build_environment(args.seed, args.install)
    manifest = json.loads((SCRIPTS / "qt-source-hashes.json").read_text())[args.version]
    use_lto = not args.no_qt_lto
    lto_setting = "(ON|TRUE|1)" if use_lto else "(OFF|FALSE|0)"
    common = ["-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release",
              f"-DBUILD_SHARED_LIBS={'OFF' if args.static else 'ON'}",
              f"-DCMAKE_INTERPROCEDURAL_OPTIMIZATION={'ON' if use_lto else 'OFF'}",
              "-DFEATURE_optimize_size=ON",
              "-DQT_BUILD_TESTS=OFF", "-DQT_BUILD_EXAMPLES=OFF", "-DQT_BUILD_BENCHMARKS=OFF",
              f"-DCMAKE_INSTALL_PREFIX={args.install.as_posix()}", f"-DCMAKE_PREFIX_PATH={args.install.as_posix()}"]
    if static_windows:
        common += ["-DFEATURE_static_runtime=ON", "-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded"]
    if sys.platform == "darwin":
        # Match Qt's supported deployment baseline instead of inheriting the
        # runner's OS version, where legacy capture APIs are already unavailable.
        # CMake's IPO flags cover C/C++; include Qt's Objective-C sources too.
        common += ["-DCMAKE_OSX_DEPLOYMENT_TARGET=13.0", "-DCMAKE_OBJC_FLAGS=-flto=thin",
                   "-DCMAKE_OBJCXX_FLAGS=-flto=thin"]
    if args.toolchain == "msvc":
        common += ["-DCMAKE_C_COMPILER=cl", "-DCMAKE_CXX_COMPILER=cl"]
    elif args.toolchain == "mingw":
        avx_assembler = f'-Wa,"{(SCRIPTS / "qt-mingw-avx.s").as_posix()}"'
        common += ["-DCMAKE_C_COMPILER=gcc", "-DCMAKE_CXX_COMPILER=g++", "-DCMAKE_CXX_FLAGS=-fno-declone-ctor-dtor",
                   # Qt's top-level assembler workaround for GCC's Windows AVX
                   # stack alignment must be present in every generated function's
                   # assembler unit, including each separate LTO partition.
                   f"-DCMAKE_EXE_LINKER_FLAGS={avx_assembler}",
                   f"-DCMAKE_SHARED_LINKER_FLAGS={avx_assembler}",
                   f"-DCMAKE_MODULE_LINKER_FLAGS={avx_assembler}"]
    records = {}
    for module, checksum in manifest.items():
        archive = f"{module}-everywhere-src-{args.version}.tar.xz"
        series = ".".join(args.version.split(".")[:2])
        source_path = f"qt/{series}/{args.version}/submodules/{archive}"
        # Qt moves older releases out of official_releases into archive.
        src = source(args.work, archive,
                     f"https://download.qt.io/official_releases/{source_path}",
                     checksum, archive.removesuffix(".tar.xz"),
                     fallback_url=f"https://download.qt.io/archive/{source_path}")
        build = args.work / f"{module}-{'static-' if args.static else ''}build"
        options = common.copy()
        if module == "qtbase":
            options += ["-DFEATURE_sql=OFF", "-DFEATURE_printsupport=OFF"]
            if static_windows:
                options += ["-DFEATURE_schannel=ON", "-DFEATURE_openssl=OFF", "-DFEATURE_system_zlib=OFF"]
            elif sys.platform == "linux":
                # Desktop X11 playback does not need Qt Quick's embedded EGLFS
                # screen-capture integration (an implicit dependency in Qt 6.8).
                options.append("-DFEATURE_eglfs=OFF")
                if static_linux:
                    # ICU library names change across Ubuntu releases.
                    options += ["-DFEATURE_xcb=ON", "-DFEATURE_openssl=ON", "-DFEATURE_icu=OFF"]
            if args.toolchain == "mingw":
                patch_mingw(src)
                options += [f"-DCMAKE_PROJECT_QtBase_INCLUDE={(SCRIPTS / 'qt-mingw-lto.cmake').as_posix()}"]
        if args.static and module == "qtdeclarative":
            # The player loads QtQuick and QtMultimedia. Skip optional QML
            # modules and styles that would only add to the SDK build time.
            unused_features = (
                "qml_labs", "quick_dialogs", "quick_particles", "quick_vectorimage",
                "quickcontrols2_fluentwinui3", "quickcontrols2_fusion", "quickcontrols2_imagine",
                "quickcontrols2_material", "quickcontrols2_stylekit", "quickcontrols2_universal",
                "quickcontrols2_windows",
            )
            options.extend(f"-DFEATURE_{feature}=OFF" for feature in unused_features)
            tools_cmake = src / "tools/CMakeLists.txt"
            tools = tools_cmake.read_text()
            # Keep the QML import scanner, type registrar and cache generator.
            optional_tools = ("qml|qmlcontextpropertydump|qmldom|qmleasing|qmlformat|qmllint|"
                              "qmlpreview|qmlprofiler|qmltc|qmltestrunner")
            required_tools = re.sub(rf"(?m)^ *add_subdirectory\(({optional_tools})\)\n", "", tools)
            if required_tools != tools:
                tools_cmake.write_text(required_tools)
            qml_internals = src / "src/qml/Qt6QmlBuildInternals.cmake"
            internals = qml_internals.read_text()
            module_call = "    qt6_add_qml_module(${target}\n"
            without_lint = module_call + "        NO_LINT\n"
            if without_lint not in internals:
                qml_internals.write_text(internals.replace(module_call, without_lint, 1))
        if module == "qtmultimedia":
            if static_windows:
                options += ["-DFEATURE_native_windows_backend=OFF"]
            elif static_linux:
                options += ["-DFEATURE_gstreamer=OFF", "-DFEATURE_pulseaudio=ON", "-DFEATURE_vaapi=ON"]
            demuxer = src / "src/plugins/multimedia/ffmpeg/playbackengine/qffmpegdemuxer.cpp"
            shutil.copyfile(SCRIPTS / "matroskaaudiopreroll.h", demuxer.with_name("matroskaaudiopreroll.h"))
            demuxer.write_text(fix_audio_seek(demuxer.read_text()))
            if args.toolchain in ("msvc", "mingw"):
                audio = demuxer.with_name("qffmpegaudiorenderer.cpp")
                audio.write_text(fix_windows_audio_sink_seek(audio.read_text()))
                d3d11 = src / "src/plugins/multimedia/ffmpeg/qffmpeghwaccel_d3d11.cpp"
                d3d11.write_text(fix_d3d11(d3d11.read_text()))
            if args.toolchain == "msvc":
                patch_msvc_multimedia(src)
            patch_video_decoder_handoff(src, args.version)
            options += [f"-DFFMPEG_DIR={sdk.as_posix()}",
                        f"-DQT_DEPLOY_FFMPEG={'OFF' if args.static else 'ON'}", "-DFEATURE_ffmpeg=ON",
                        "-DFEATURE_spatialaudio=OFF",
                        # Clear these cached settings when upgrading an existing work directory.
                        "-DCMAKE_DISABLE_FIND_PACKAGE_Qt6Qml=OFF", "-DCMAKE_DISABLE_FIND_PACKAGE_Qt6Quick=OFF"]
        run("cmake", "-S", src, "-B", build, *options)
        cache = (build / "CMakeCache.txt").read_text()
        if not re.search(rf"^CMAKE_INTERPROCEDURAL_OPTIMIZATION:[^=]+={lto_setting}$", cache, re.M):
            raise RuntimeError(f"Unexpected CMake IPO setting for {module}")
        if module == "qtbase" and not re.search(rf"^QT_FEATURE_ltcg:INTERNAL={lto_setting}$", cache, re.M):
            raise RuntimeError("Unexpected QtBase LTCG feature")
        ninja = (build / "build.ninja").read_text()
        if bool(re.search(r"(-flto|[-/]GL)([= ;\n]|$)", ninja)) != use_lto:
            raise RuntimeError(f"Unexpected compiler LTO flags for {module}")
        run("cmake", "--build", build, "--parallel", args.parallel)
        run("cmake", "--install", build, "--strip")
        records[module] = {"sha256": checksum, "lto": use_lto, "optimize_size": True}
        if args.static and module == "qtbase":
            sdk = static_ffmpeg_sdk(args)
    # Cached installs retain evidence of the checked source build configuration.
    (args.install / "lto-build.json").write_text(json.dumps({
        "qt": args.version, "static": args.static, "modules": records,
    }, indent=2))


if __name__ == "__main__":
    main()
