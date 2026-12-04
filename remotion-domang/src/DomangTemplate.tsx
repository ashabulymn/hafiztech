import {
  AbsoluteFill,
  interpolate,
  OffthreadVideo,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";

export type DomangProps = {
  title: string;
  subtitle: string;
  lowerThird: string;
  caption: string;
  outro: string;
};

// Warna konsisten Domang's World:
// hijau topi Domang #2E7D32, krem hangat #FFF6E5, cokelat gelap #3E2723,
// merah balon #E53935 sebagai aksen.
const GREEN = "#2E7D32";
const GREEN_LIGHT = "#43A047";
const CREAM = "#FFF6E5";
const DARK = "#3E2723";
const RED = "#E53935";

export const DomangTemplate: React.FC<DomangProps> = ({
  title,
  subtitle,
  lowerThird,
  caption,
  outro,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  // ---- 0-2 dtk (frame 0-60): judul spring masuk dengan overshoot ----
  const titleSpring = spring({
    frame,
    fps,
    config: { damping: 11, stiffness: 120, mass: 0.6 },
  });
  const titleScale = interpolate(titleSpring, [0, 1], [0.5, 1]);
  const titleOpacity = interpolate(titleSpring, [0, 1], [0, 1]);
  const subtitleOpacity = interpolate(frame, [18, 35], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const subtitleY = interpolate(frame, [18, 35], [24, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  // Judul memudar keluar di akhir segmen intro
  const titleFadeOut = interpolate(frame, [50, 60], [1, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  // ---- 2-7 dtk (frame 60-210): lower-third slide-in ----
  const lowerThirdX = interpolate(frame, [60, 78], [-560, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const lowerThirdOpacity = interpolate(frame, [60, 72], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const lowerThirdFade = interpolate(frame, [195, 210], [1, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  // ---- Subtitle per kata: "Look!" lalu "A red balloon!" ----
  const words = caption.split(" ");
  const wordVisible = (i: number) => {
    const start = 70 + i * 18;
    return interpolate(frame, [start, start + 10], [0, 1], {
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
    });
  };
  const captionOpacity = interpolate(frame, [65, 75], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const captionFade = interpolate(frame, [195, 210], [1, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  // ---- Progress bar: lebar mengikuti frame (interpolate murni) ----
  const progress = interpolate(frame, [0, 269], [0, 100], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  // ---- 7-9 dtk (frame 210-270): outro, tombol pop satu per satu ----
  const outroIn = interpolate(frame, [210, 225], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const likePop = spring({
    frame: frame - 218,
    fps,
    config: { damping: 9, stiffness: 160, mass: 0.5 },
  });
  const subPop = spring({
    frame: frame - 232,
    fps,
    config: { damping: 9, stiffness: 160, mass: 0.5 },
  });

  return (
    <AbsoluteFill style={{ backgroundColor: CREAM, fontFamily: "Arial, sans-serif" }}>
      {/* Footage utama: klip meadow, jalan sepanjang 9 detik */}
      <AbsoluteFill>
        <OffthreadVideo src={staticFile("meadow.mp4")} />
      </AbsoluteFill>

      {/* Lapisan gelap tipis di atas footage agar teks terbaca */}
      <AbsoluteFill
        style={{
          background:
            "linear-gradient(to bottom, rgba(62,39,35,0.25) 0%, rgba(62,39,35,0) 30%, rgba(62,39,35,0) 60%, rgba(62,39,35,0.45) 100%)",
        }}
      />

      {/* ===== 0-2 dtk: JUDUL ===== */}
      {frame < 60 && (
        <AbsoluteFill
          style={{
            justifyContent: "center",
            alignItems: "center",
            opacity: titleOpacity * titleFadeOut,
          }}
        >
          <div
            style={{
              transform: `scale(${titleScale})`,
              backgroundColor: CREAM,
              borderRadius: 28,
              padding: "28px 56px",
              textAlign: "center",
              boxShadow: "0 12px 40px rgba(62,39,35,0.35)",
              borderTop: `10px solid ${GREEN}`,
            }}
          >
            <div style={{ fontSize: 76, fontWeight: 900, color: GREEN, lineHeight: 1 }}>
              {title}
            </div>
            <div
              style={{
                fontSize: 36,
                fontWeight: 700,
                color: DARK,
                marginTop: 12,
                opacity: subtitleOpacity,
                transform: `translateY(${subtitleY}px)`,
              }}
            >
              {subtitle}
            </div>
            <div style={{ fontSize: 26, color: RED, marginTop: 10 }}>{"\u25CF"} red balloon</div>
          </div>
        </AbsoluteFill>
      )}

      {/* ===== 2-7 dtk: LOWER-THIRD + SUBTITLE ===== */}
      {frame >= 60 && frame < 210 && (
        <>
          <div
            style={{
              position: "absolute",
              left: 40,
              bottom: 92,
              transform: `translateX(${lowerThirdX}px)`,
              opacity: lowerThirdOpacity * lowerThirdFade,
              backgroundColor: GREEN,
              color: "#fff",
              borderRadius: 14,
              padding: "14px 26px",
              fontSize: 34,
              fontWeight: 800,
              boxShadow: "0 8px 24px rgba(0,0,0,0.35)",
            }}
          >
            {lowerThird}
          </div>

          <div
            style={{
              position: "absolute",
              left: 0,
              right: 0,
              bottom: 30,
              display: "flex",
              justifyContent: "center",
              opacity: captionOpacity * captionFade,
            }}
          >
            <div
              style={{
                backgroundColor: "rgba(62,39,35,0.85)",
                color: "#fff",
                borderRadius: 12,
                padding: "10px 28px",
                fontSize: 32,
                fontWeight: 700,
              }}
            >
              {words.map((w, i) => (
                <span key={i} style={{ opacity: wordVisible(i), marginRight: 10 }}>
                  {w}
                </span>
              ))}
            </div>
          </div>
        </>
      )}

      {/* ===== Progress bar (selalu terlihat, 0-9 dtk) ===== */}
      <div
        style={{
          position: "absolute",
          left: 0,
          right: 0,
          bottom: 0,
          height: 10,
          backgroundColor: "rgba(255,255,255,0.45)",
        }}
      >
        <div style={{ width: `${progress}%`, height: 10, backgroundColor: GREEN_LIGHT }} />
      </div>

      {/* ===== 7-9 dtk: OUTRO ===== */}
      {frame >= 210 && (
        <AbsoluteFill
          style={{
            justifyContent: "center",
            alignItems: "center",
            backgroundColor: "rgba(255,246,229,0.94)",
            opacity: outroIn,
          }}
        >
          <div style={{ fontSize: 64, fontWeight: 900, color: GREEN }}>{outro}</div>
          <div style={{ display: "flex", gap: 36, marginTop: 32 }}>
            <div
              style={{
                transform: `scale(${interpolate(likePop, [0, 1], [0.4, 1])})`,
                backgroundColor: RED,
                color: "#fff",
                borderRadius: 999,
                padding: "18px 40px",
                fontSize: 34,
                fontWeight: 800,
              }}
            >
              {"\u2665"} Like
            </div>
            <div
              style={{
                transform: `scale(${interpolate(subPop, [0, 1], [0.4, 1])})`,
                backgroundColor: GREEN,
                color: "#fff",
                borderRadius: 999,
                padding: "18px 40px",
                fontSize: 34,
                fontWeight: 800,
              }}
            >
              Subscribe
            </div>
          </div>
          <div style={{ fontSize: 24, color: DARK, marginTop: 26 }}>
            Domang&apos;s World &bull; Tesso Nilo
          </div>
        </AbsoluteFill>
      )}
    </AbsoluteFill>
  );
};
