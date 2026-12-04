// Word timings for "Domang's Red Balloon Bounce" (Blender Short, 17s @ 30fps).
// Source: faster-whisper-small on the 4 VO lines (Domang voice), each
// shifted by its line start in the video:
//   L1 "Look! A red balloon!"            starts 0.400s (f13)
//   L2 "Bounce, bounce... up, up..."     starts 3.900s (f118)
//   L3 "Got it! Red is my favorite color!" starts 7.400s (f223)
//   L4 "Like and subscribe for more fun with Domang!" starts 11.733s (f353)
// Whisper heard "doming." for the last word — display text corrected to
// "Domang!" (timing kept from the measurement).
export type KaraokeWord = { w: string; start: number; end: number }; // seconds, Short time

export const KARAOKE_WORDS: KaraokeWord[] = [
  // L1 — Look! A red balloon!
  { w: "Look!", start: 0.4, end: 0.86 },
  { w: "A", start: 1.56, end: 1.74 },
  { w: "red", start: 1.74, end: 2.22 },
  { w: "balloon!", start: 2.22, end: 2.86 },
  // L2 — Bounce, bounce... up, up...
  { w: "Bounce,", start: 3.9, end: 4.42 },
  { w: "bounce.", start: 4.48, end: 4.84 },
  { w: "Up,", start: 5.62, end: 6.1 },
  { w: "up.", start: 6.4, end: 6.64 },
  // L3 — Got it! Red is my favorite color!
  { w: "Got", start: 7.4, end: 7.74 },
  { w: "it!", start: 7.74, end: 8.0 },
  { w: "Red", start: 8.32, end: 8.84 },
  { w: "is", start: 8.84, end: 9.34 },
  { w: "my", start: 9.34, end: 9.62 },
  { w: "favorite", start: 9.62, end: 10.36 },
  { w: "color.", start: 10.36, end: 10.92 },
  // L4 — Like and subscribe for more fun with Domang!
  { w: "Like", start: 11.733, end: 12.233 },
  { w: "and", start: 12.233, end: 12.593 },
  { w: "subscribe", start: 12.593, end: 13.153 },
  { w: "for", start: 13.153, end: 13.753 },
  { w: "more", start: 13.753, end: 14.193 },
  { w: "fun", start: 14.193, end: 14.773 },
  { w: "with", start: 14.773, end: 15.213 },
  { w: "Domang!", start: 15.213, end: 16.073 },
];

// Phrases (natural TTS pauses between them). L4 is split in two so the
// 8-word line fits the karaoke box.
export const KARAOKE_PHRASES: number[][] = [
  [0, 1, 2, 3],
  [4, 5, 6, 7],
  [8, 9, 10, 11, 12, 13, 14],
  [15, 16, 17],
  [18, 19, 20, 21, 22],
];
