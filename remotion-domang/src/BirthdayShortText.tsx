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
import { KARAOKE_PHRASES, KARAOKE_WORDS } from "./birthdayWords";

// Birthday Short (text version) — rebuilt from the RAW meet-domang clip so
// the three titles can actually animate (they were burned into the old file).
// 10 detik @ 24fps, 720x1280. Base = raw window 10.5-20.5s (frames 252-491).
// VO starts at 0.3s (frame 7). Karaoke timings = faster-whisper-small,
// real measured word times (see birthdayWords.ts).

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
  floatAmp?: number;
}> = ({ text, top, fontSize, color, delay, floatAmp = 0 }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps;
  const pop = spring({
    frame: frame - delay,
    fps,
    config: { damping: 10, stiffness: 140, mass: 0.6 },
  });
  const floatY = floatAmp * Math.sin((t * Math.PI * 2) / 2);
  return (
    <div
      style={{
        position: "absolute",
        left: 0,
        right: 0,
        top: top + floatY,
        display: "flex",
        justifyContent: "center",
        transform: `scale(${0.5 + 0.5 * pop})`,
        opacity: pop,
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

  // Find the active phrase (first word start - 0.05s .. last word end + 0.35s)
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
          maxWidth: 640,
        }}
      >
        {activePhrase.map((wi) => {
          const word = KARAOKE_WORDS[wi];
          const isCurrent = t >= word.start && t <= word.end;
          const isSpoken = t > word.end;
          // Kata yang akan datang tetap ukuran penuh (hanya redup) — kalau
          // diperkecil, kotak layout-nya tetap lebar dan celahnya terlihat
          // renggang. Hanya kata yang sedang diucapkan yang membesar.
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
                fontSize: 36,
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

export const BirthdayShortText: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  // Outro pills: pop satu per satu di detik 8
  const likePop = spring({
    frame: frame - 192,
    fps,
    config: { damping: 9, stiffness: 160, mass: 0.5 },
  });
  const subPop = spring({
    frame: frame - 204,
    fps,
    config: { damping: 9, stiffness: 160, mass: 0.5 },
  });
  const outroOpacity = interpolate(frame, [192, 202], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <AbsoluteFill style={{ fontFamily: FONT, overflow: "hidden", backgroundColor: "#000" }}>
      {/* Footage: raw window 10.5-20.5s, audio mentah dibuang */}
      <AbsoluteFill>
        <OffthreadVideo
          src={staticFile("birthday-raw.mp4")}
          startFrom={252}
          endAt={491}
          volume={0}
        />
      </AbsoluteFill>

      {/* VO Domang, mulai 0.3 detik (frame 7) */}
      <Audio src={staticFile("birthday-vo.mp3")} startFrom={7} />

      {/* Lapisan gelap tipis atas + bawah supaya teks terbaca */}
      <AbsoluteFill
        style={{
          background:
            "linear-gradient(to bottom, rgba(62,39,35,0.30) 0%, rgba(62,39,35,0) 22%, rgba(62,39,35,0) 68%, rgba(62,39,35,0.40) 100%)",
        }}
      />

      {/* ===== Judul: pop-in + melayang pelan ===== */}
      <Title text="Happy Birthday, Domang!" top={48} fontSize={44} color="#fff" delay={0} floatAmp={3} />
      <Title text="I'm 5 Today!" top={116} fontSize={40} color={YELLOW} delay={18} floatAmp={2} />

      {/* ===== Karaoke: kata menyala mengikuti ucapan ===== */}
      <Karaoke />

      {/* ===== Outro Like & Subscribe (detik 8-10) ===== */}
      {frame >= 192 && (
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
