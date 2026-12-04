import React from "react";
import {
  AbsoluteFill,
  Audio,
  Img,
  interpolate,
  OffthreadVideo,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { S1E1_PAGES, S1E1_WORDS } from "./s1e1Words";

// Domang's World S1E1 master v5 — new intro + karaoke episode + new outro.
// Replaces v4's intro v2 (0-4.0s) and outro v1 (436.792-446.8s).
// - S1E1Intro: 4.0s logo sting (windup 0-0.8s, impact frame 24, settle,
//   hold). Synthesized sting audio (whoosh + thump, thump at 0.8s).
// - S1E1Karaoke: v4 video [4.0s .. 436.792s] with karaoke subtitles.
//   Words from the VERIFIED script (s1e1Words.ts), timings from
//   faster-whisper-small per-scene transcription. The karaoke bar is a
//   FIXED opaque pill (x 80..1840, y 900..1036) that fully covers v4's
//   baked-in subtitle pill (measured union y 910..1026, x 94..1826),
//   so only the karaoke words are ever visible.
// - S1E1Outro: 20s end-screen plate. Branding in the LEFT third only;
//   right two-thirds intentionally quiet for YouTube's subscribe +
//   next-video elements. Nothing within ~10% of edges or the bottom band.

const FPS = 30;
const W = 1920;
const H = 1080;
const GOLD = "#FFD66B";
const GREEN = "#2E7D46";
const GREEN_ACCENT = "#4E945D";
const BAR = { x: 80, y: 900, w: 1760, h: 136 };

// ---------------------------------------------------------------- intro
const IMPACT = Math.round(0.8 * FPS); // 24

export const S1E1Intro: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  // Overshoot spring from 1.18 -> 1 starting at IMPACT: the "snap".
  const scale = spring({
    frame: frame - IMPACT,
    fps,
    config: { damping: 9, mass: 0.5 },
    from: 1.18,
    to: 1,
  });
  const logoOpacity = frame < IMPACT ? 0 : 1;
  const flash = interpolate(frame - IMPACT, [0, 6], [0.9, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  // Tagline pops in during settle, then holds.
  const tagPop = spring({
    frame: frame - (IMPACT + 12),
    fps,
    config: { damping: 11, stiffness: 120, mass: 0.7 },
  });
  const tagOpacity = interpolate(frame - (IMPACT + 12), [0, 10], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  return (
    <AbsoluteFill
      style={{
        background: "#FFFFFF",
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        justifyContent: "center",
      }}
    >
      <Audio src={staticFile("sting.mp3")} />
      <Img
        src={staticFile("domang-logo.png")}
        style={{
          width: 520,
          height: 520,
          opacity: logoOpacity,
          transform: `scale(${scale})`,
          borderRadius: 60,
        }}
      />
      <div
        style={{
          marginTop: 44,
          fontFamily: "'DejaVu Sans', sans-serif",
          fontWeight: 700,
          fontSize: 76,
          letterSpacing: 2,
          color: GREEN,
          opacity: tagOpacity,
          transform: `scale(${0.6 + 0.4 * tagPop})`,
        }}
      >
        Domang&rsquo;s World
      </div>
      <div
        style={{
          position: "absolute",
          inset: 0,
          background: "#fff",
          opacity: flash,
          pointerEvents: "none",
        }}
      />
    </AbsoluteFill>
  );
};

// -------------------------------------------------------------- karaoke
const KaraokeBar: React.FC<{ t: number }> = ({ t }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  // Active page: last page whose window contains t (overlap -> newest wins).
  let page = null as null | (typeof S1E1_PAGES)[number];
  for (const p of S1E1_PAGES) {
    if (t >= p.start && t <= p.end) page = p;
    else if (p.start > t) break;
  }
  if (!page) return null;
  // Words in page order (wordIdx is already in spoken order across lines).
  const pageWords = page.wordIdx.map((i) => S1E1_WORDS[i]);
  let cursor = 0;
  return (
    <div
      style={{
        position: "absolute",
        left: BAR.x,
        top: BAR.y,
        width: BAR.w,
        height: BAR.h,
        background: "rgb(30,30,30)",
        borderRadius: BAR.h / 2,
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        justifyContent: "center",
        padding: "0 40px",
      }}
    >
      {page.lines.map((line, li) => {
        const lineWords = pageWords.slice(cursor, cursor + line.length);
        cursor += line.length;
        return (
        <div
          key={li}
          style={{
            fontFamily: "'DejaVu Sans', sans-serif",
            fontWeight: 700,
            fontSize: 62,
            lineHeight: 1.15,
            color: "#fff",
            textAlign: "center",
            whiteSpace: "nowrap",
          }}
        >
          {lineWords.map((w, wi) => {
            const isCurrent = t >= w.start && t <= w.end;
            const isSpoken = t > w.end;
            const pop = interpolate(
              frame,
              [w.start * fps - 120, w.start * fps - 120 + 4],
              [0.9, 1.12],
              { extrapolateLeft: "clamp", extrapolateRight: "clamp" }
            );
            return (
              <span
                key={`${li}-${wi}`}
                style={{
                  display: "inline-block",
                  color: isCurrent ? GOLD : "#fff",
                  opacity: isCurrent || isSpoken ? 1 : 0.45,
                  transform: isCurrent ? `scale(${pop})` : "scale(1)",
                  textShadow: isCurrent
                    ? "0 0 18px rgba(255,214,107,0.9), 0 3px 10px rgba(0,0,0,0.6)"
                    : "0 3px 10px rgba(0,0,0,0.6)",
                }}
              >
                {w.w}
                {"\u00A0"}
              </span>
            );
          })}
        </div>
        );
      })}
    </div>
  );
};

export const S1E1Karaoke: React.FC = () => {
  const frame = useCurrentFrame();
  // Global v4-master seconds: this comp starts at v4 time 4.0s.
  const t = (frame + 120) / FPS;
  return (
    <AbsoluteFill style={{ background: "#000" }}>
      <OffthreadVideo
        src={staticFile("media/s1e1-v4.mp4")}
        startFrom={120}
        style={{ width: "100%", height: "100%", objectFit: "cover" }}
      />
      <Audio src={staticFile("media/s1e1-v4-audio.m4a")} startFrom={120} />
      <KaraokeBar t={t} />
    </AbsoluteFill>
  );
};

// --------------------------------------------------------------- outro
export const S1E1Outro: React.FC = () => {
  const frame = useCurrentFrame();
  const fade = interpolate(frame, [0, 18], [0, 1], { extrapolateRight: "clamp" });
  return (
    <AbsoluteFill style={{ background: "#FFFFFF", opacity: fade }}>
      {/* LEFT THIRD only: pale green brand panel (x 0..640). */}
      <div
        style={{
          position: "absolute",
          left: 0,
          top: 0,
          width: 640,
          height: H,
          background: "#F2F8F3",
        }}
      />
      <div style={{ position: "absolute", left: 80, top: 90, width: 560 }}>
        <Img src={staticFile("domang-logo.png")} style={{ width: 220, height: 220, borderRadius: 28 }} />
        <div
          style={{
            fontFamily: "'DejaVu Sans', sans-serif",
            fontWeight: 700,
            fontSize: 56,
            color: GREEN,
            marginTop: 24,
            lineHeight: 1.15,
          }}
        >
          Domang&rsquo;s World
        </div>
        <div
          style={{
            fontFamily: "'DejaVu Sans', sans-serif",
            fontWeight: 700,
            fontSize: 30,
            color: GREEN_ACCENT,
            marginTop: 16,
          }}
        >
          Subscribe for more &rarr;
        </div>
      </div>
      {/* RIGHT TWO-THIRDS: intentionally quiet for YouTube's subscribe
          circle + next-video card. Nothing drawn here. */}
    </AbsoluteFill>
  );
};

// Composition durations:
//   intro 4.0s (120f) | karaoke 436.792-4.0 = 432.792s (12984f) | outro 20s (600f)
//   v5 total = 456.792s
export const S1E1V5_DURATIONS = { intro: 120, karaoke: 12984, outro: 600 };
