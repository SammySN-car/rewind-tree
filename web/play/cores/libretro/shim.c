/* Any emulator with the libretro interface, behind the functions that `../dingbat/src/lib.rs`
   has, so that `engine/core.js` can use all of them alike. One instance plays one game.

   It has no files, no network and no clock: the time of day comes with every frame, and
   `core.js` answers every other question of the C library with "there is no such thing". So a
   game can do nothing but calculate, and does the same again when it is played again. */

#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>
#include <time.h>

#include "libretro.h"

/* The emulators have names of their own such as `error`, so these begin with `page_`. */
#define OUT(name) __attribute__((export_name(#name)))

#ifndef OPTIONS
#define OPTIONS
#endif

static const char *const options[] = {OPTIONS NULL, NULL};

static uint8_t *rom, *room_, *out_;
static size_t rom_size, room_size, out_size, out_room;
static uint32_t *picture_;
static int16_t *sound_;
static size_t sounds, sound_room;
static unsigned width_, height_;
static double fps_ = 60, rate_ = 44100;
static enum retro_pixel_format format = RETRO_PIXEL_FORMAT_0RGB1555;
static uint32_t held_;
static bool draw_, ready, running;
static double clock_;
static int zone_;
static char why[256];

#ifdef PLAYSTATION
/* A PlayStation's emulator reads the disc while it plays, by the name of a file. That is the
   only one there is, and what the page has given stands for it. */
FILE *__wrap_fopen(const char *restrict name, const char *restrict how) {
  return strncmp(name, "/game.", 6) || how[0] != 'r' ? NULL : fmemopen(rom, rom_size, "rb");
}
static const char *file_name(void) {
  static const char *const kinds[][2] = {{"PS-X EXE", "/game.exe"}, {"MComprHD", "/game.chd"},
                                         {"\0PBP", "/game.pbp"}};
  for (size_t i = 0; i < sizeof kinds / sizeof *kinds; i++)
    if (rom_size > 8 && !memcmp(rom, kinds[i][0], i == 2 ? 4 : 8)) return kinds[i][1];
  return "/game.bin";
}
#endif

#ifdef MAPS_A_FILE
/* Another one looks into the folder for its file, which has this name, reads the beginning, and
   then has the whole of it mapped into its memory. There it is already, and is only read. */
#include <errno.h>
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
enum { NUMBER = 900 };   /* of the open file */
static bool is_game(const char *name) { return !strcmp(name, MAPS_A_FILE); }
FILE *__wrap_fopen(const char *restrict name, const char *restrict how) {
  return is_game(name) && how[0] == 'r' ? fmemopen(rom, rom_size, "rb") : NULL;
}
int __wrap_open(const char *name, int how, ...) {
  if (is_game(name) && (how & O_ACCMODE) == O_RDONLY) return NUMBER;
  errno = ENOENT;
  return -1;
}
int __wrap_stat(const char *restrict name, struct stat *restrict out) {
  const size_t length = strlen(name);
  const bool folder = !strncmp(name, MAPS_A_FILE, length) && MAPS_A_FILE[length] == '/';
  memset(out, 0, sizeof *out);
  out->st_mode = folder ? S_IFDIR | 0555 : S_IFREG | 0444;
  out->st_size = folder ? 0 : (off_t)rom_size;
  if (folder || is_game(name)) return 0;
  errno = ENOENT;
  return -1;
}
void *__wrap_mmap(void *at, size_t size, int may, int how, int file, off_t from) {
  (void)at, (void)how;
  const bool can = file == NUMBER && may == PROT_READ && !from && size <= rom_size;
  return can ? rom : MAP_FAILED;
}
int __wrap_munmap(void *at, size_t size) { return (void)at, (void)size, 0; }
#endif

static void *more(void *old, size_t size) {
  void *new = realloc(old, size ? size : 1);
  if (!new) abort();
  return new;
}

/* ---- the time of day, in place of that of the C library ---- */

time_t time(time_t *out) {
  time_t now = (time_t)clock_;
  if (out) *out = now;
  return now;
}
int gettimeofday(struct timeval *restrict out, void *restrict zone) {
  (void)zone;
  if (out) *out = (struct timeval){.tv_sec = (time_t)clock_};
  return 0;
}
int clock_gettime(clockid_t which, struct timespec *out) {
  (void)which;
  *out = (struct timespec){.tv_sec = (time_t)clock_};
  return 0;
}
clock_t clock(void) { return 0; }
/* The page knows how far this place is from UTC. */
struct tm *localtime_r(const time_t *restrict at, struct tm *restrict out) {
  time_t here = *at + zone_;
  return gmtime_r(&here, out);
}
struct tm *localtime(const time_t *at) {
  static struct tm out;
  return localtime_r(at, &out);
}

/* ---- what the emulator asks and gives ---- */

static void RETRO_CALLCONV say(enum retro_log_level level, const char *text, ...) {
  if (level < RETRO_LOG_ERROR) return;
  va_list values;
  va_start(values, text);
  vsnprintf(why, sizeof why, text, values);
  va_end(values);
}

#ifdef RETRO_ENVIRONMENT_GET_GAME_INFO_EXT
static struct retro_game_info_ext game_;
#endif

static void take_size(const struct retro_game_geometry *size) {
  if (running) return;   /* the page has one size for a whole game */
  width_ = size->base_width;
  height_ = size->base_height;
}

static bool RETRO_CALLCONV ask(unsigned what, void *data) {
  switch (what) {
  case RETRO_ENVIRONMENT_SET_PIXEL_FORMAT:
    format = *(const enum retro_pixel_format *)data;
    return true;
  case RETRO_ENVIRONMENT_GET_LOG_INTERFACE:
    ((struct retro_log_callback *)data)->log = say;
    return true;
  case RETRO_ENVIRONMENT_GET_VARIABLE: {
    struct retro_variable *wanted = data;
    for (const char *const *option = options; *option; option += 2)
      if (!strcmp(*option, wanted->key)) {
        wanted->value = option[1];
        return true;
      }
    wanted->value = NULL;
    return false;
  }
  case RETRO_ENVIRONMENT_GET_VARIABLE_UPDATE:
    *(bool *)data = false;
    return true;
  case RETRO_ENVIRONMENT_GET_SYSTEM_DIRECTORY:
  case RETRO_ENVIRONMENT_GET_SAVE_DIRECTORY:
    *(const char **)data = "/";
    return true;
  case RETRO_ENVIRONMENT_GET_CAN_DUPE:
  case RETRO_ENVIRONMENT_GET_INPUT_BITMASKS:
    if (data) *(bool *)data = true;
    return true;
  case RETRO_ENVIRONMENT_SET_GEOMETRY:
    take_size(data);
    return true;
  case RETRO_ENVIRONMENT_SET_SYSTEM_AV_INFO:
    take_size(&((struct retro_system_av_info *)data)->geometry);
    return true;
#ifdef RETRO_ENVIRONMENT_GET_GAME_INFO_EXT
  case RETRO_ENVIRONMENT_GET_GAME_INFO_EXT:   /* or some would look for a file */
    *(const struct retro_game_info_ext **)data = &game_;
    return true;
#endif
  case RETRO_ENVIRONMENT_GET_AUDIO_VIDEO_ENABLE:
    *(int *)data = 2 | (draw_ ? 1 : 0);
    return true;
  case RETRO_ENVIRONMENT_SET_INPUT_DESCRIPTORS:
  case RETRO_ENVIRONMENT_SET_CONTROLLER_INFO:
  case RETRO_ENVIRONMENT_SET_MEMORY_MAPS:
  case RETRO_ENVIRONMENT_SET_SUPPORT_NO_GAME:
  case RETRO_ENVIRONMENT_SET_PERFORMANCE_LEVEL:
  case RETRO_ENVIRONMENT_SET_SERIALIZATION_QUIRKS:
  case RETRO_ENVIRONMENT_SET_VARIABLES:
    return true;
  }
  return false;
}

static uint32_t colour(const uint8_t *line, unsigned x) {
  unsigned r, g, b;
  if (format == RETRO_PIXEL_FORMAT_XRGB8888) {
    uint32_t dot = ((const uint32_t *)line)[x];
    return 0xFF000000u | (dot & 0xFF) << 16 | (dot & 0xFF00) | (dot >> 16 & 0xFF);
  }
  uint16_t dot = ((const uint16_t *)line)[x];
  b = dot & 31;
  if (format == RETRO_PIXEL_FORMAT_RGB565) {
    r = dot >> 11, g = dot >> 5 & 63;
    g = g << 2 | g >> 4;
  } else {
    r = dot >> 10 & 31, g = dot >> 5 & 31;
    g = g << 3 | g >> 2;
  }
  return 0xFF000000u | (b << 3 | b >> 2) << 16 | g << 8 | (r << 3 | r >> 2);
}
static uint32_t between(uint32_t a, uint32_t b) {
  return ((a ^ b) & 0xFEFEFEFEu) / 2 + (a & b);
}

/* The picture always has the size that the game began with. One that is smaller stands in the
   middle, one with twice the dots is made smaller (or larger, if it has half), and of a larger one the middle is seen. */
static void RETRO_CALLCONV show(const void *data, unsigned width, unsigned height,
                                size_t pitch) {
  if (!data || !draw_ || !picture_) return;
  unsigned across = width_, fine_x = width >= 2 * across - 32 && width > across + 128;
  unsigned fine_y = height >= 2 * height_ - 32;
  unsigned twice = 2 * width <= across;   /* dots that are twice as wide as high */
  unsigned w = width << twice >> fine_x, h = height >> fine_y;
  int left = ((int)across - (int)w) / 2, top = ((int)height_ - (int)h) / 2;
  for (unsigned y = 0; y < height_; y++) {
    uint32_t *to = picture_ + y * width_;
    int from_y = (int)y - top;
    if (from_y < 0 || from_y >= (int)h) {
      for (unsigned x = 0; x < width_; x++) to[x] = 0xFF000000u;
      continue;
    }
    const uint8_t *line = (const uint8_t *)data + ((size_t)from_y << fine_y) * pitch;
    for (unsigned x = 0; x < across; x++) {
      int from_x = (int)x - left;
      uint32_t dot = 0xFF000000u;
      if (from_x >= 0 && from_x < (int)w)
        dot = fine_x ? between(colour(line, 2 * from_x), colour(line, 2 * from_x + 1))
                     : colour(line, from_x >> twice);
      to[x] = dot;
    }
  }
}

static unsigned fewer = 1;
static void hear_one_more(int left, int right) {
  if (sounds + 2 > sound_room)
    sound_ = more(sound_, sizeof *sound_ * (sound_room = 2 * (sounds + 2048)));
  sound_[sounds++] = (int16_t)left;
  sound_[sounds++] = (int16_t)right;
}
static size_t RETRO_CALLCONV hear(const int16_t *data, size_t frames) {
  static int left, right;
  static unsigned heard;
  if (fewer > 1) {   /* a page can play no more than 96000 a second */
    for (size_t i = 0; i < frames; i++) {
      left += data[2 * i], right += data[2 * i + 1];
      if (++heard < fewer) continue;
      hear_one_more(left / (int)heard, right / (int)heard);
      left = right = 0, heard = 0;
    }
    return frames;
  }
  if (sounds + 2 * frames > sound_room)
    sound_ = more(sound_, sizeof *sound_ * (sound_room = 2 * (sounds + 2 * frames)));
  memcpy(sound_ + sounds, data, 4 * frames);
  sounds += 2 * frames;
  return frames;
}
static void RETRO_CALLCONV hear_one(int16_t left, int16_t right) {
  hear((const int16_t[]){left, right}, 1);
}
static void RETRO_CALLCONV look(void) {}
static int16_t RETRO_CALLCONV press(unsigned port, unsigned device, unsigned index, unsigned id) {
  /* The bits of `held_` in the order of BUTTONS in `core.js`, 14 for each player. */
#ifdef PLAYSTATION
  enum { KNOWN = 14 };   /* it has another button for each first finger */
  static const uint8_t bits[16] = {1, 3, 7, 6, 8, 9, 10, 11, 0, 2, 4, 5, 12, 13};
#elif defined VIRTUAL_BOY
  enum { KNOWN = 16, NO = 31 };   /* x, l2, y and r2 are the pad on the right */
  static const uint8_t bits[16] = {1, NO, 7, 6, 8, 9, 10, 11, 0, NO, 4, 5, 2, 12, 3, 13};
#elif defined PLACES   /* its buttons are elsewhere on the page, 31 is nowhere */
  static const uint8_t bits[] = {PLACES};
  enum { KNOWN = sizeof bits };
#else
  enum { KNOWN = 12 };
  static const uint8_t bits[16] = {1, 3, 7, 6, 8, 9, 10, 11, 0, 2, 4, 5};
#endif
  (void)index;
  if (port > 1 || (device & RETRO_DEVICE_MASK) != RETRO_DEVICE_JOYPAD) return 0;
  const unsigned held = held_ >> 14 * port;
  if (id < KNOWN) return held >> bits[id] & 1;
  if (id != RETRO_DEVICE_ID_JOYPAD_MASK) return 0;
  int all = 0;
  for (int i = 0; i < KNOWN; i++) all |= (held >> bits[i] & 1) << i;
  return all;
}

/* ---- what the page calls ---- */

OUT(rom_room) uint8_t *page_rom_room(size_t size) {
  if (running) retro_unload_game();
  running = false;
  rom = more(rom, rom_size = size);
  return rom;
}
OUT(room) uint8_t *page_room(size_t size) {
  if (size > room_size) room_ = more(room_, room_size = size);
  return room_;
}
static void set_clock(double clock, int zone) { clock_ = clock, zone_ = zone; }

static uint8_t *memory_of(size_t *size) {
  *size = running ? retro_get_memory_size(RETRO_MEMORY_SAVE_RAM) : 0;
  uint8_t *memory = *size ? retro_get_memory_data(RETRO_MEMORY_SAVE_RAM) : NULL;
  if (!memory) *size = 0;
  return memory;
}

/* How many play. Some games wait for whoever has the second pad of a PlayStation, so it is only
   plugged in when somebody does. */
static int players = 1;
OUT(players) void page_players(int count) {
  players = count;
#ifdef PLAYSTATION
  if (running)
    retro_set_controller_port_device(1, count > 1 ? RETRO_DEVICE_JOYPAD : RETRO_DEVICE_NONE);
#endif
}
/* `system` is not needed, as each emulator is a file of its own; some of them know several
   consoles by the ending of the name. */
OUT(start) bool page_start(unsigned system, size_t save, double clock, int zone) {
  static uint8_t *copy;
  static const char *const names[] = {NAMES};
  if (running) retro_unload_game();
  running = false;
  why[0] = 0;
  set_clock(clock, zone);
  if (!ready) {
    retro_set_environment(ask);
    retro_set_video_refresh(show);
    retro_set_audio_sample(hear_one);
    retro_set_audio_sample_batch(hear);
    retro_set_input_poll(look);
    retro_set_input_state(press);
    retro_init();
    ready = true;
  }
#ifdef PLAYSTATION
  struct retro_game_info game = {.path = file_name()};
  (void)names, (void)copy, (void)system;
#else
#if defined MAPS_A_FILE || defined WHOLE_MEMORY
  copy = rom;   /* these make their own */
#else
  /* Some emulators change what they are given. */
  copy = more(copy, rom_size);
  memcpy(copy, rom, rom_size);
#endif
  const unsigned known = sizeof names / sizeof *names;
  struct retro_game_info game = {.path = names[system < known ? system : 0], .data = copy,
                                 .size = rom_size};
#ifdef MAPS_A_FILE
  game.path = MAPS_A_FILE;
#endif
#endif
#ifdef RETRO_ENVIRONMENT_GET_GAME_INFO_EXT
  game_ = (struct retro_game_info_ext){.full_path = game.path, .dir = "/", .name = "game",
    .ext = strrchr(game.path, '.') + 1, .data = copy, .size = rom_size,
    .persistent_data = true};
#endif
  if (!retro_load_game(&game)) {
    if (!why[0]) strcpy(why, "the emulator refuses this game");
    return false;
  }
  struct retro_system_av_info about = {0};
  retro_get_system_av_info(&about);
  take_size(&about.geometry);
  /* Some only know after the first picture. */
  static const unsigned sizes[][2] = {SIZES};
  unsigned which = system < sizeof sizes / sizeof *sizes ? system : 0;
  if (sizes[which][0]) width_ = sizes[which][0], height_ = sizes[which][1];
  fps_ = about.timing.fps, rate_ = about.timing.sample_rate;
  fewer = rate_ > 96000 ? (unsigned)(rate_ / 44100) : 1;
  rate_ /= fewer;
  running = true;
  for (unsigned port = 0; port < 2; port++)
    retro_set_controller_port_device(port, RETRO_DEVICE_JOYPAD);
  page_players(players);
  picture_ = more(picture_, 4 * width_ * height_);
  for (unsigned i = 0; i < width_ * height_; i++) picture_[i] = 0xFF000000u;
  size_t size;
  uint8_t *memory = memory_of(&size);
  if (memory) memcpy(memory, room_, save < size ? save : size);
  sounds = 0;
#ifdef WHOLE_MEMORY
  free(rom);   /* or it would be in every state */
  rom = NULL, rom_size = 0;
#endif
  return true;
}

OUT(run) void page_run(uint32_t held, int touch, double clock, int zone, bool draw) {
  (void)touch;
  set_clock(clock, zone);
  held_ = held, draw_ = draw;
  sounds = 0;
  if (running) retro_run();
#ifdef WHOLE_MEMORY
  draw_ = false;   /* a state is the same whether somebody has seen the frame or not */
#endif
}
OUT(picture) uint32_t *page_picture(void) { return picture_; }
OUT(width) unsigned page_width(void) { return width_; }
OUT(height) unsigned page_height(void) { return height_; }
OUT(fps) double page_fps(void) { return fps_; }
OUT(rate) double page_rate(void) { return rate_; }
OUT(sound) int16_t *page_sound(void) { return sound_; }
OUT(sound_len) size_t page_sound_len(void) { return sounds; }

static uint8_t *room_out(size_t size) {
  if (size > out_room) out_ = more(out_, out_room = size);
  out_size = size;
  return out_;
}
OUT(out) uint8_t *page_out(void) { return out_; }
OUT(state) size_t page_state(void) {
  size_t size = running ? retro_serialize_size() : 0;
#ifdef PLAYSTATION
  /* The memory card is not in its states. A game that has just saved would find that save
     also after going back to before it. */
  size_t card;
  const uint8_t *memory = memory_of(&card);
  if (!size || !retro_serialize(room_out(size + card), size)) return out_size = 0;
  if (card) memcpy(out_ + size, memory, card);
  return out_size;
#endif
  memset(room_out(size), 0, size);
  if (!size || !retro_serialize(out_, size)) out_size = 0;
#ifdef SHORT_STATES
  while (out_size && !out_[out_size - 1]) out_size--;
#endif
  return out_size;
}
#ifdef SAVES_IN_ROM
/* A Neo Geo Pocket saves into its cartridge. Its emulator adds what was written there to a
   state, which so becomes longer, and leaves it there when it takes a state from before. */
#include "mednafen/ngp/flash.h"
#include "mednafen/ngp/rom.h"
static bool fits(size_t size) {
  if (size < 32 || memcmp(room_, "MDFNSVST", 8)) return false;
  memcpy(ngpc_rom.data, ngpc_rom.orig_data, ngpc_rom.length);
  static uint8_t nothing[64];   /* a list of no changes */
  do_flash_read(nothing);
  return true;
}
#elif defined PLAYSTATION
static bool fits(size_t size) {
  size_t card, state = retro_serialize_size();
  uint8_t *memory = memory_of(&card);
  if (size != state + card || memcmp(room_, "STv4 PCSX", 9)) return false;
  if (card) memcpy(memory, room_ + state, card);
  return true;
}
#elif defined STATES_GROW
/* An Arduboy's flash chip is only in a state where the game has written into it. */
static bool fits(size_t size) { return size > 0; }
#elif defined SHORT_STATES
/* Another one has room in its states for the largest level that there could be, and more when
   there is more in one. The nothing at the end is left out, and comes back here. */
static bool fits(size_t size) {
  size_t whole = retro_serialize_size();
  page_room(whole);
  memset(room_ + size, 0, room_size - size);
  return true;
}
#else
static bool fits(size_t size) { return size == retro_serialize_size(); }
#endif
#ifdef WHOLE_MEMORY
/* An emulator without states of its own. It is one thread that rests between two frames, so all
   it knows is then in its memory, and `core.js` takes that from here up to `used`. What is
   under the end of the stack is left over from calls that have ended, and the picture is
   drawn again. In another build everything lies elsewhere, so each has its own `mark`. */
#include <emscripten/stack.h>
#include <unistd.h>
static const char mark[] = BUILD;
OUT(mark) const char *page_mark(void) { return mark; }
OUT(mark_len) size_t page_mark_len(void) { return sizeof mark; }
OUT(used) size_t page_used(void) { return (size_t)sbrk(0); }
OUT(stack) size_t page_stack(void) { return emscripten_stack_get_end(); }
OUT(stack_end) size_t page_stack_end(void) { return emscripten_stack_get_base(); }
#endif
OUT(load) bool page_load(size_t size) {
  sounds = 0;
#ifdef SHORT_STATES
  if (running && fits(size) && retro_unserialize(room_, room_size)) return true;
#else
  if (running && fits(size) && retro_unserialize(room_, size)) return true;
#endif
  strcpy(why, "it does not belong to this emulator");
  return false;
}
OUT(battery) size_t page_battery(void) {
  size_t size;
  uint8_t *memory = memory_of(&size);
  if (size) memcpy(room_out(size), memory, size);
  return size;
}
/* The console's own memory, in which an AI sees where everything is. */
OUT(ram) const uint8_t *page_ram(void) {
  return running ? retro_get_memory_data(RETRO_MEMORY_SYSTEM_RAM) : NULL;
}
OUT(ram_len) size_t page_ram_len(void) {
  return page_ram() ? retro_get_memory_size(RETRO_MEMORY_SYSTEM_RAM) : 0;
}
OUT(chip) double page_chip(void) { return 0; }
OUT(off) bool page_off(void) { return false; }
OUT(error) const char *page_error(void) { return why; }
OUT(error_len) size_t page_error_len(void) { return strlen(why); }
