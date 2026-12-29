# The PlayStation 2 of this site

`../core/` has the emulator [Play!](https://github.com/jpd002/Play-) by Jean-Philip
Desjardins (BSD 2-Clause), compiled for browsers with the changes in this folder, and a
free sound driver. No file of Sony's is needed, and none is here.

| file | bytes | SHA-256 |
| --- | --- | --- |
| `Play.js` | 181,910 | `289824a27c3c87ddb9e77e8f6cd185add00edbed2caa26852bda1cb03318c834` |
| `Play.wasm` | 2,373,479 | `f960d703a165bf7cc678673632689b99db4e7c7fad7cb8f57e4ad09cda1a8825` |
| `LIBSD` | 15,813 | `fc5e94504f5d5d9363bf6066b6b7a1f4302a8d1e4f8e6e647f16a8ef8e980477` |

## What is changed

`play.patch`, `codegen.patch` and `dependencies.patch` hold all of it. In short:

- **Speed.** Numbers too small to matter made WebAssembly's vector multiplication a hundred
  times slower: they are zero before it now, as they are on the real machine. Flags of the
  vector units are worked out once for a block of their program. Every picture has its own
  moment to end, so that sleeps that are a bit too long do not add up. LibreQuake's opening
  scene went from 38 to 60 pictures a second.
- **Games made with today's free tools** ask the console's second processor for things that
  the emulator did not know: drivers they bring along with their files, motors and sticks of
  the pad, versions of modules, discs through a driver of their own.
- **Pictures.** The console asks whether the corner of a dot is in a shape, the graphics chip
  of a PC looks at its middle. A shift of not quite half a dot makes both the same. Before,
  thin letters were missing.
- **For this page:** pause, speed, volume, two pads with sticks, saving and loading of the
  whole machine, reading ahead from the disc, and no `eval`.

## Building it

With Git, CMake, Ninja and [Emscripten](https://emscripten.org) 7.0.5:

```sh
git config --global core.autocrlf false   # the patches need the line ends as they are
git clone https://github.com/jpd002/Play-.git play && cd play
git checkout fcca0c4 && git submodule update --init --recursive
S=path/to/rewind-tree/web/play/ps2/source
git apply $S/play.patch
git -C deps/CodeGen apply $S/codegen.patch
git -C deps/Dependencies apply $S/dependencies.patch
emcmake cmake --preset wasm-ninja -B out -DBUILD_PSFPLAYER=OFF \
  "-DCMAKE_CXX_FLAGS=-include cstdlib -include cstddef -Wno-everything"
cmake --build out --config Release --target Play
```

`Play.js` and `Play.wasm` are then in `out/Source/ui_js/`. `LIBSD` is
`iop/irx/libsd.irx` of [PS2SDK](https://github.com/ps2dev/ps2sdk) 2.0.0, unchanged. If a new
build cannot read moments that visitors saved with the last one, count `BUILD` in
`../machine.js` up.

## The games

`../games.json` lists them, with their authors and licences, and each folder in `../games/`
has the full text. `librequake.py` and `scummvm.py` make the discs from the files that the
authors publish, `disc.py` writes the ISO 9660 image, and `games.py` packs everything for the
page. The other games are the authors' own files.

## What it needs of a browser

Threads with shared memory. Browsers allow them only to a page whose files come with two
headers. GitHub Pages does not send these, so `../sw.js` adds them, and the page loads itself
once more on the first visit.

## Speed

Measured on 29 December 2026 in Chrome, on a laptop with a Core i5-12450H and the graphics
of its processor. 100 % is a real console. The last column is how much of the time the
emulator had work to do: at 100 there is no room left.

| game | speed | busy |
| --- | --- | --- |
| LibreQuake, opening scene | 97 to 101 % | 100 % |
| LibreQuake, playing the first level | 98 to 101 % | 29 to 31 % |
| Beneath a Steel Sky | 100 % | 6 to 14 % |
| Flight of the Amazon Queen | 100 % | 15 to 29 % |
| Speedy Duck 3D | 100 % | 34 to 40 % |
| Assteroids | 100 % | 8 to 9 % |
| Snake, Pong | 100 % | 3 to 4 % |

LibreQuake loads for some 20 seconds. Large commercial games were not tried.
