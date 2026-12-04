// Word timings from faster-whisper-small on the VO file (01_Domang.mp3),
// shifted +0.3s (VO start in the Short). 13 words, real measured times.
export type KaraokeWord = { w: string; start: number; end: number }; // seconds, Short time

export const KARAOKE_WORDS: KaraokeWord[] = [
  { w: "Look,", start: 0.760, end: 1.440 },
  { w: "it's", start: 1.660, end: 1.780 },
  { w: "my", start: 1.780, end: 1.960 },
  { w: "birthday!", start: 1.960, end: 2.540 },
  { w: "I'm", start: 3.420, end: 3.680 },
  { w: "five", start: 3.680, end: 4.160 },
  { w: "today!", start: 4.160, end: 4.680 },
  { w: "Thank", start: 5.660, end: 5.980 },
  { w: "you", start: 5.980, end: 6.220 },
  { w: "for", start: 6.220, end: 6.420 },
  { w: "celebrating", start: 6.420, end: 7.080 },
  { w: "with", start: 7.080, end: 7.580 },
  { w: "me!", start: 7.580, end: 7.800 },
];

// Phrases (natural TTS pauses between them)
export const KARAOKE_PHRASES: number[][] = [[0, 1, 2, 3], [4, 5, 6], [7, 8, 9, 10, 11, 12]];
