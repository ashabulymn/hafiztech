import {
  AbsoluteFill,
  Audio,
  interpolate,
  OffthreadVideo,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { KARAOKE_PHRASES, KARAOKE_WORDS } from "./balloonWords";

// "Domang's Red Balloon Bounce" — Blender 3D Short, 17s @ 30fps, 1080x1920.
// Footage = Blender render (Sunny Meadow, soft cinematic: warm light, gentle
// DOF, soft shadows, slow push-in). VO = Domang (avocado_v2:vdc_NOID72).
// Karaoke timings = faster-whisper-small, real measured word times
// (see balloonWords.ts). Title pops in at the start, fades by 2.5s.
// Outro Like/Subscribe pills pop in when the VO says "Like and subscribe".

const FONT = "'DejaVu Sans', Arial, Helvetica, sans-serif";
const GREEN = "#2E7D32";
const RED = "#E53935";
const YELLOW = "#FFD66B";
const DARK = "#3E2723";

const Title: React.FC<{
  text: string;
  top: number;
  fontSize: number;
  color: string;
  delay: number;
  fadeOutFrame: number;
}> = ({ text, top, fontSize, color, delay, fadeOutFrame }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const pop = spring({
    frame: frame - delay,
    fps,
    config: { damping: 10, stiffness: 140, mass: 0.6 },
  });
  const opacity = interpolate(
    frame,
    [fadeOutFrame - 12, fadeOutFrame],
    [1, 0],
    { extrapolateLeft: "clamp", extrapolateRight: "clamp" }
  );
  return (
    <div
      style={{
        position: "absolute",
        left: 0,
        right: 0,
        top,
        display: "flex",
        justifyContent: "center",
        transform: `scale(${0.5 + 0.5 * pop})`,
        opacity: pop * opacity,
      }}
    >
      <div
        style={{
          fontFamily: FONT,
          fontSize,
          fontWeight: 900,
          color,
          letterSpacing: 1,
          textAlign: "center",
          textShadow:
            "0 2px 0 rgba(62,39,35,0.9), 0 0 2px rgba(62,39,35,0.9), 2px 0 0 rgba(62,39,35,0.9), -2px 0 0 rgba(62,39,35,0.9), 0 4px 16px rgba(0,0,0,0.35)",
          padding: "0 16px",
        }}
      >
        {text}
      </div>
    </div>
  );
};

const Karaoke: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps;

  let activePhrase: number[] | null = null;
  let phraseIn = 0;
  let phraseOut = 1;
  for (const phrase of KARAOKE_PHRASES) {
    const first = KARAOKE_WORDS[phrase[0]];
    const last = KARAOKE_WORDS[phrase[phrase.length - 1]];
    const start = first.start - 0.05;
    const end = last.end + 0.35;
    if (t >= start && t <= end) {
      activePhrase = phrase;
      phraseIn = interpolate(t, [start, start + 0.15], [0, 1], {
        extrapolateLeft: "clamp",
        extrapolateRight: "clamp",
      });
      phraseOut = interpolate(t, [end - 0.2, end], [1, 0], {
        extrapolateLeft: "clamp",
        extrapolateRight: "clamp",
      });
      break;
    }
  }
  if (!activePhrase) return null;

  return (
    <div
      style={{
        position: "absolute",
        left: 0,
        right: 0,
        bottom: 150,
        textAlign: "center",
        opacity: phraseIn * phraseOut,
      }}
    >
      <div
        style={{
          display: "inline-block",
          backgroundColor: "rgba(62,39,35,0.88)",
          borderRadius: 14,
          padding: "12px 26px",
          textAlign: "center",
          maxWidth: 760,
        }}
      >
        {activePhrase.map((wi) => {
          const word = KARAOKE_WORDS[wi];
          const isCurrent = t >= word.start && t <= word.end;
          const isSpoken = t > word.end;
          const currentPop = interpolate(
            frame,
            [word.start * fps, word.start * fps + 4],
            [0.9, 1.1],
            { extrapolateLeft: "clamp", extrapolateRight: "clamp" }
          );
          const scale = isCurrent ? currentPop : 1;
          const wordOpacity =
            isCurrent || isSpoken
              ? interpolate(
                  frame,
                  [word.start * fps, word.start * fps + 4],
                  [0, 1],
                  { extrapolateLeft: "clamp", extrapolateRight: "clamp" }
                )
              : 0.35;
          return (
            <span
              key={wi}
              style={{
                fontFamily: FONT,
                fontSize: 40,
                fontWeight: 900,
                color: isCurrent ? YELLOW : "#fff",
                opacity: wordOpacity,
                transform: `scale(${scale})`,
                marginRight: 18,
                display: "inline-block",
                textShadow: "0 2px 6px rgba(0,0,0,0.4)",
              }}
            >
              {word.w}
            </span>
          );
        })}
      </div>
    </div>
  );
};

export const BalloonBounceShort: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  // Outro pills: pop in when the VO says "Like and subscribe" (f353+).
  const likePop = spring({
    frame: frame - 360,
    fps,
    config: { damping: 9, stiffness: 160, mass: 0.5 },
  });
  const subPop = spring({
    frame: frame - 372,
    fps,
    config: { damping: 9, stiffness: 160, mass: 0.5 },
  });
  const outroOpacity = interpolate(frame, [360, 370], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <AbsoluteFill style={{ fontFamily: FONT, overflow: "hidden", backgroundColor: "#000" }}>
      {/* Footage: Blender render, silent */}
      <AbsoluteFill>
        <OffthreadVideo src={staticFile("balloon-footage.mp4")} volume={0} />
      </AbsoluteFill>

      {/* VO Domang (mixed, starts 0.4s in) */}
      <Audio src={staticFile("balloon-vo.mp3")} />

      {/* Thin dark gradient top + bottom so text reads over the meadow */}
      <AbsoluteFill
        style={{
          background:
            "linear-gradient(to bottom, rgba(62,39,35,0.30) 0%, rgba(62,39,35,0) 22%, rgba(62,39,35,0) 68%, rgba(62,39,35,0.40) 100%)",
        }}
      />

      {/* Title: pops in at the start, fades by 2.5s (frame 75) */}
      <Title
        text="Domang's Red Balloon Bounce"
        top={48}
        fontSize={44}
        color="#fff"
        delay={0}
        fadeOutFrame={75}
      />

      {/* Karaoke: word lights up as Domang says it */}
      <Karaoke />

      {/* Outro Like & Subscribe (from f360 to the end) */}
      {frame >= 360 && (
        <div
          style={{
            position: "absolute",
            left: 0,
            right: 0,
            bottom: 28,
            display: "flex",
            justifyContent: "center",
            gap: 20,
            opacity: outroOpacity,
          }}
        >
          <div
            style={{
              transform: `scale(${0.4 + 0.6 * likePop})`,
              backgroundColor: RED,
              color: "#fff",
              borderRadius: 999,
              padding: "12px 30px",
              fontSize: 30,
              fontWeight: 900,
              boxShadow: "0 8px 24px rgba(0,0,0,0.35)",
            }}
          >
            {"\u2665"} Like
          </div>
          <div
            style={{
              transform: `scale(${0.4 + 0.6 * subPop})`,
              backgroundColor: GREEN,
              color: "#fff",
              borderRadius: 999,
              padding: "12px 30px",
              fontSize: 30,
              fontWeight: 900,
              boxShadow: "0 8px 24px rgba(0,0,0,0.35)",
            }}
          >
            Subscribe
          </div>
        </div>
      )}
    </AbsoluteFill>
  );
};
