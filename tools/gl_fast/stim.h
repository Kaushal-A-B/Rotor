// The stimulus of tools/gl_fast/lockstep.cpp as a class, so that the fault simulator can replay exactly the same pins (random programs and host commands, or the host
// frames of a recorded run with random input pins). step(t, ui, uio) updates the pin levels that apply just after clock edge t.
#pragma once
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>
#include "trace.h"

struct Stim {
  uint64_t rs = 1;
  uint32_t gap = 200;
  bool fw = false;
  Trace tr;
  std::vector<Ev> hostev;
  size_t hi = 0;
  uint64_t host_end = 0, frame_start = 0, next_frame = 100;
  uint32_t frame_word = 0;
  bool in_frame = false;
  int wri_left = 0, wri_addr = 0, stage = 0;
  int gen = 1;                                   // 1: the original generator; 2: also structured instruction words and bursts of input-pin activity (below); 3: gen 2 and resets in the middle of the run
  // gen 3: rst is the level of rst_n. A reset comes every 3,000 .. 150,000 clocks at random (an own generator, so that the other generators' pins do not change) and lasts one clock
  // in three, otherwise up to 60; the host-link pins are scrambled when it starts and a frame under way is dropped, as when a host resets the chip while it talks to it
  int rst = 1; bool in_rst = false; uint64_t rs2 = 0, rst_next = 0, rst_end = 0;
  uint64_t rnd2() { rs2 ^= rs2 >> 12; rs2 ^= rs2 << 25; rs2 ^= rs2 >> 27; return rs2 * 2685821657736338717ull; }
  uint32_t rn2(uint32_t n) { return (uint32_t)((rnd2() >> 11) % n); }
  uint64_t bnext = 0; uint32_t bp = 20, bb = 0, bflip = 8;

  uint64_t rnd() { rs ^= rs >> 12; rs ^= rs << 25; rs ^= rs >> 27; return rs * 2685821657736338717ull; }
  uint32_t rn(uint32_t n) { return (uint32_t)((rnd() >> 11) % n); }

  // gen 2: words that set the chip up the way firmware does (small values into the bit-clock, pin, serial and CRC registers) instead of whatever 16 random bits are
  uint32_t structured_word() {
    static const uint8_t small[] = {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 12, 15, 16, 0x20, 0x40, 0x41, 0x42, 0x43, 0x44, 0x45, 0x46, 0x47, 0x48, 0x4a, 0x55, 0xaa, 0xf0, 0xff};
    static const uint8_t csrs[] = {0, 1, 1, 2, 3, 3, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 13, 14, 14, 15, 15, 16, 16, 17, 17, 17, 18, 18, 18, 19, 20, 20, 21, 22, 23, 24, 25, 26, 27, 27, 27, 28, 29, 30};
    uint32_t s = rn(100), rd = rn(8);
    uint32_t imm = rn(3) == 0 ? rn(256) : small[rn(sizeof small)];
    if (s < 26) return (4u << 11) | (rd << 8) | imm;                          // ldi
    if (s < 36) return (5u << 11) | (rd << 8) | imm;                          // ldh
    if (s < 76) return (31u << 11) | (rd << 8) | csrs[rn(sizeof csrs)];       // csrw
    if (s < 88) return (30u << 11) | (rd << 8) | csrs[rn(sizeof csrs)];       // csrr
    if (s < 93) return 3u << 11;                                              // sync
    return (uint32_t)((28 - rn(2)) << 11) | (rd << 8) | rn(40);               // djnz, jmp
  }

  uint32_t random_word(int kind) {
    if (gen >= 2 && rn(100) < 55) return structured_word();
    uint32_t op;
    uint32_t r = rn(100);
    if (r < 12) op = 30 + rn(2);            // csrr, csrw
    else if (r < 22) op = 24 + rn(5);       // jumps and calls
    else if (r < 26) op = 3;                // sync
    else if (r < 28) op = 29;               // wpin
    else if (r < 29) op = 1;                // halt
    else op = rn(32);
    uint32_t rd = rn(8), low = rn(256);
    uint32_t w = (op << 11) | (rd << 8) | low;
    if (op == 30 || op == 31) w = (op << 11) | (rd << 8) | (rn(8) << 5) | rn(31);
    if (op >= 24 && op <= 28 && kind == 0) w = (op << 11) | (rd << 8) | rn(160);   // jump targets inside the program
    return w;
  }

  bool init(uint64_t seed, const std::string& mode, const std::string& tracefile, uint32_t rate, int generator = 1) {
    gen = generator;
    rs2 = seed * 0xD1B54A32D192ED03ull + 0x7654321ull; for (int i = 0; i < 8; i++) rnd2();
    rst_next = 3000 + rn2(150000);
    rs = seed * 0x9E3779B97F4A7C15ull + 0x1234567ull; for (int i = 0; i < 8; i++) rnd();
    // the input pins' activity of this run: mean gap between changes 1/16 .. 16 times the rate
    uint32_t sh_a = rn(5), sh_b = rn(5);                  // (two statements: the order of evaluation of the two calls is then fixed)
    gap = std::max<uint32_t>(2, rate >> sh_a) << sh_b;
    fw = (mode == "fw");
    if (fw && !load_trace(tracefile.c_str(), tr)) return false;
    for (auto& e : tr.ev) if (e.kind == 0) hostev.push_back(e);        // CSN, SCK, MOSI changes of the recorded frames
    if (!hostev.empty()) host_end = hostev.back().t + 8;
    next_frame = fw ? host_end + 400 : 100;
    return true;
  }

  void step(uint64_t t, int& ui, int& uio) {
    if (fw && hi < hostev.size()) {
      while (hi < hostev.size() && hostev[hi].t <= t) { const Ev& e = hostev[hi++]; ui = (ui & ~(1 << e.a)) | (e.b << e.a); }
    } else {
      if (!in_frame && t >= next_frame) {
        // choose the next command
        uint32_t cmd, addr = 0, w = 0;
        if (wri_left > 0) { cmd = 0x01; addr = wri_addr++; w = random_word(rn(4) ? 0 : 1); wri_left--; }
        else {
          uint32_t r = rn(100);
          if (!fw && stage == 0) { wri_left = 40 + rn(121); wri_addr = 0; stage = 1; cmd = 0x04; addr = 0; w = 0; }
          else if (r < 6) { wri_left = 1 + rn(160); wri_addr = rn(160); cmd = 0x01; addr = wri_addr++; w = random_word(rn(4) ? 0 : 1); wri_left--; }
          else if (r < 14) { cmd = 0x03; w = rn(16); }
          else if (r < 20) { cmd = 0x05; addr = rn(2); w = rn(65536); }
          else if (r < 32) { cmd = 0x06; addr = rn(4); w = rn(65536); }
          else if (r < 44) { cmd = 0x07; addr = rn(4); }
          else if (r < 52) { cmd = 0x08; }
          else if (r < 62) { cmd = 0x09; addr = rn(32); }
          else if (r < 68) { cmd = 0x0A; addr = rn(4); }
          else if (r < 72) { cmd = 0x0B; }
          else if (r < 76) { cmd = 0x0C; addr = rn(4); w = rn(160); }
          else if (r < 80) { cmd = 0x04; w = rn(16); }
          else if (r < 90) { cmd = 0x0D; addr = rn(256); w = rn(65536); }
          else if (r < 95) { cmd = 0x0E; addr = rn(256); }
          else if (r < 98) { cmd = 0x0F; w = rn(2); }
          else { cmd = rn(16); addr = rn(256); w = rn(65536); }
        }
        frame_word = (cmd << 24) | (addr << 16) | (w & 0xFFFF);
        in_frame = true; frame_start = t;
      }
      if (in_frame) {
        uint64_t o = t - frame_start;
        if (o == 0) ui &= ~(1 << CSN);
        else if (o >= 4 && o < 388) {
          uint64_t q = (o - 4) % 12, i = (o - 4) / 12;
          if (q == 0) { ui = (ui & ~(1 << MOSI)) | (((frame_word >> (31 - i)) & 1) << MOSI); ui &= ~(1 << SCK); }
          else if (q == 6) ui |= 1 << SCK;
        }
        else if (o == 388) ui &= ~(1 << SCK);
        else if (o == 392) ui |= 1 << CSN;
        else if (o == 399) { in_frame = false; next_frame = t + 1 + (rn(3) == 0 ? rn(4000) : rn(40)); }
      }
    }
    if (gen == 3) {
      if (!in_rst && t >= rst_next) {
        in_rst = true; rst = 0; rst_end = t + (rn2(3) == 0 ? 1 + rn2(2) : 1 + rn2(60));
        uint32_t m = rn2(8);                                   // the host-link pins as the host leaves them: any of the eight levels, sometimes the idle one
        if (m != 0) { ui = (ui & ~((1 << CSN) | (1 << SCK) | (1 << MOSI))) | (((m >> 0) & 1) << CSN) | (((m >> 1) & 1) << SCK) | (((m >> 2) & 1) << MOSI); }
        else ui = (ui & ~((1 << SCK) | (1 << MOSI))) | (1 << CSN);
        in_frame = false; next_frame = t + 1 + rn2(8) * rn2(40);
        if (rn2(4) == 0) { wri_left = 0; stage = 0; }
        if (rn2(3) == 0) { int b = rn2(13); if (b < 5) ui ^= 1 << b; else uio ^= 1 << (b - 5); }   // and an input pin that changes with it
      } else if (in_rst && t >= rst_end) {
        in_rst = false; rst = 1; rst_next = t + 3000 + rn2(150000);
      }
    }
    // the other input pins
    if (rn(gap) == 0) { int b = rn(13); if (b < 5) ui ^= 1 << b; else uio ^= 1 << (b - 5); }
    if (gen >= 2) {
      // bursts: for a few tens of thousands of clocks one input pin is looked at every bp clocks and flips with probability 1/bflip, so that it makes runs of equal bits at
      // about the bit rate of a thread (what bit stuffing, NRZI and end-of-packet detection have to work on)
      if (t >= bnext) { bp = 5 + rn(60); bb = rn(13); bflip = 2 + rn(10); bnext = t + 20000 + rn(60000); }
      if (t % bp == 0 && rn(bflip) == 0) { if (bb < 5) ui ^= 1 << bb; else uio ^= 1 << (bb - 5); }
    }
  }
};
