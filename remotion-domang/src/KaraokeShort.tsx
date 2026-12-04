// Komposisi karaoke GENERIK untuk pipeline Shorts HAFIZTECH
// (app/karaoke.py — props JSON: {words, durationSec, fps, width, height}).
// Lapisan teks TRANSPARAN (tanpa video/audio) untuk di-overlay ffmpeg
// ke klip Shorts. Durasi komposisi dihitung dari props.durationSec lewat
// calculateMetadata di Root.tsx — bukan angka tetap.
// Gaya mengikuti skill id 2 (Subtitle Tengah + Voice-Over): subtitle
// TENGAH frame, teks hitam tebal outline putih ukuran 48, font Baloo 2;
// kata yang sedang diucapkan merah kanon #E63946 + pop kecil.
// Judul/spring-pop TIDAK ada di sini — props tidak membawa judul.
// 5 Des 2026 — long-form: komposisi yang SAMA dipakai ulang untuk
// KaraokeLongform (Root.tsx, 1280x720 @ 15fps); tipografi diskala dari
// props.width supaya tidak render vertikal untuk video landscape.
import { AbsoluteFill, interpolate, useCurrentFrame, useVideoConfig } from "remotion";

export type KaraokeShortWord = { w: string; start: number; end: number };
export type KaraokeShortProps = {
  words: KaraokeShortWord[];
  durationSec: number;
  fps: number;
  width: number;
  height: number;
};

const FONT = "'Baloo 2', 'Fredoka', Arial, sans-serif";
const RED = "#E63946";
const INK = "#141414";
const OUTLINE =
  "0 2px 0 #fff, 0 -2px 0 #fff, 2px 0 0 #fff, -2px 0 0 #fff, " +
  "2px 2px 0 #fff, -2px -2px 0 #fff, 2px -2px 0 #fff, -2px 2px 0 #fff, " +
  "0 0 6px rgba(255,255,255,0.9), 0 4px 14px rgba(0,0,0,0.35)";

const MAX_WORDS_PER_LINE = 4;
const GAP_SPLIT_S = 0.8;

export type KaraokeLine = {
  words: KaraokeShortWord[];
  start: number;
  end: number;
};

/** Kelompokkan kata menjadi baris tampilan: pisah bila jeda > 0,8 dtk
 *  atau baris sudah 4 kata. */
export function buildKaraokeLines(words: KaraokeShortWord[]): KaraokeLine[] {
  const lines: KaraokeLine[] = [];
  let cur: KaraokeShortWord[] = [];
  const flush = () => {
    if (cur.length) {
      lines.push({
        words: cur,
        start: cur[0].start,
        end: cur[cur.length - 1].end,
      });
      cur = [];
    }
  };
  for (const w of words) {
    if (cur.length) {
      const prev = cur[cur.length - 1];
      if (w.start - prev.end > GAP_SPLIT_S || cur.length >= MAX_WORDS_PER_LINE) {
        flush();
      }
    }
    cur.push(w);
  }
  flush();
  return lines;
}

export const KaraokeShort: React.FC<KaraokeShortProps> = ({ words, width }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  // 5 Des 2026 — long-form: skala tipografi dari props.width supaya
  // komposisi yang sama bisa dipakai vertikal (720x1280, font 48px)
  // maupun horizontal (1280x720, font ~72px). Acuan S1E1V5: 56–76px @
  // 1920x1080 — font dibatasi maks 72px supaya subtitle tengah tidak
  // terlalu besar di layar lebar.
  const w = width || 720;
  const fontSize = Math.min(72, Math.round(48 * (w / 720)));
  const maxWidth = Math.min(1080, Math.round(640 * (w / 720)));
  const t = frame / fps;
  const lines = buildKaraokeLines(words ?? []);
  let active: KaraokeLine | null = null;
  for (const line of lines) {
    if (t >= line.start - 0.05 && t <= line.end + 0.35) {
      active = line;
      break;
    }
  }
  if (!active) return null;
  const lineIn = interpolate(
    t,
    [active.start - 0.05, active.start + 0.15],
    [0, 1],
    { extrapolateLeft: "clamp", extrapolateRight: "clamp" }
  );
  const lineOut = interpolate(
    t,
    [active.end + 0.15, active.end + 0.35],
    [1, 0],
    { extrapolateLeft: "clamp", extrapolateRight: "clamp" }
  );
  return (
    <AbsoluteFill
      style={{ display: "flex", alignItems: "center", justifyContent: "center" }}
    >
      <div
        style={{
          opacity: lineIn * lineOut,
          textAlign: "center",
          maxWidth,
          padding: "0 24px",
        }}
      >
        {active.words.map((word, i) => {
          const isCurrent = t >= word.start && t <= word.end;
          const isSpoken = t > word.end;
          const pop = interpolate(
            frame,
            [word.start * fps, word.start * fps + 4],
            [0.9, 1.12],
            { extrapolateLeft: "clamp", extrapolateRight: "clamp" }
          );
          const wordOpacity =
            isCurrent || isSpoken
              ? interpolate(
                  frame,
                  [word.start * fps, word.start * fps + 4],
                  [0, 1],
                  { extrapolateLeft: "clamp", extrapolateRight: "clamp" }
                )
              : 0.4;
          return (
            <span
              key={`${i}-${word.w}`}
              style={{
                fontFamily: FONT,
                fontSize,
                fontWeight: 800,
                color: isCurrent ? RED : INK,
                opacity: wordOpacity,
                transform: `scale(${isCurrent ? pop : 1})`,
                marginRight: 14,
                display: "inline-block",
                textShadow: OUTLINE,
                lineHeight: 1.25,
              }}
            >
              {word.w}
            </span>
          );
        })}
      </div>
    </AbsoluteFill>
  );
};
