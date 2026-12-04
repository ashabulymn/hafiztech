import {
  AbsoluteFill,
  Img,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";

// Domang ulang tahun — cutout asli (kepala/badan/lengan) digerakkan dengan
// spring + gelombang sinus supaya gerakannya halus (bukan waypoint linear).
// 10 detik @ 30fps, 1280x720.

const SKY_TOP = "#7EC8E3";
const SKY_BOTTOM = "#CDEFF8";
const GRASS = "#8FD18B";
const SUN = "#FFD66B";
const RED = "#E63946";
const GREEN = "#3E7C4F";
const DARK = "#251E1A";

const CONFETTI_COLORS = ["#E63946", "#FFD66B", "#8FD18B", "#4A90D9", "#9B7ED9", "#FF9F43"];

// Geometri Domang di kanvas (gambar asli 1280x1920, skala 0.24 -> 307x461)
const SCALE = 0.24;
const DOMANG_W = 1280 * SCALE;
const DOMANG_H = 1920 * SCALE;
const DOMANG_X = (1280 - DOMANG_W) / 2;
const DOMANG_Y = 576 - DOMANG_H;
// Titik pivot dalam px tampilan (px gambar * SCALE)
const SHOULDER_L = { x: 330 * SCALE, y: 1010 * SCALE };
const SHOULDER_R = { x: 900 * SCALE, y: 1010 * SCALE };
const NECK = { x: 640 * SCALE, y: 1000 * SCALE };

const Cloud: React.FC<{ top: number; speed: number; offset: number; scale: number }> = ({
  top,
  speed,
  offset,
  scale,
}) => {
  const frame = useCurrentFrame();
  const x = ((frame * speed + offset) % 1680) - 200;
  return (
    <div style={{ position: "absolute", left: x, top, transform: `scale(${scale})` }}>
      <div style={{ position: "absolute", width: 90, height: 34, borderRadius: 17, background: "#fff" }} />
      <div style={{ position: "absolute", left: 18, top: -18, width: 56, height: 56, borderRadius: 28, background: "#fff" }} />
      <div style={{ position: "absolute", left: 52, top: -10, width: 44, height: 44, borderRadius: 22, background: "#fff" }} />
    </div>
  );
};

export const DomangBirthday: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps; // detik

  // ---- Lompat + squash & stretch (1 lompatan/detik) ----
  const air = Math.pow(Math.abs(Math.sin((t * Math.PI) / 1)), 0.8); // 0 tanah, 1 puncak
  const jumpY = -26 * air;
  const scaleY = 1.03 - 0.06 * (1 - air); // tanah 0.97 (pipih), puncak 1.03 (melar)
  const scaleX = 1 + (1 - scaleY) * 0.6;

  // ---- Senam: ayunan kosinus 2 detik (halus di ujung) ----
  // CSS rotate positif = searah jarum jam (layar y ke bawah): lengan kiri
  // ke luar butuh +, lengan kanan ke luar butuh -.
  const swing = 0.5 - 0.5 * Math.cos((t * Math.PI * 2) / 2);
  const armLAngle = 65 * swing;
  const armRAngle = -15 * swing;

  // ---- Kepala miring ±3°, periode 2 detik ----
  const headTilt = 3 * Math.sin((t * Math.PI * 2) / 2);

  // ---- Judul: spring pop + melayang pelan ----
  const titleSpring = spring({ frame, fps, config: { damping: 10, stiffness: 140, mass: 0.6 } });
  const titleScale = 0.5 + 0.5 * titleSpring;
  const titleFloat = 3 * Math.sin((t * Math.PI * 2) / 2);

  // ---- Balon: naik-turun + goyang pelan ----
  const balloonY = 10 * Math.sin((t * Math.PI * 2) / 2);
  const balloonSway = 2.5 * Math.sin((t * Math.PI * 2) / 3);

  // ---- Matahari berdenyut pelan ----
  const sunPulse = 1 + 0.03 * Math.sin((t * Math.PI * 2) / 3);

  // ---- Outro Like & Subscribe: spring pop di detik 8 ----
  const outroSpring = spring({
    frame: frame - 240,
    fps,
    config: { damping: 9, stiffness: 160, mass: 0.5 },
  });

  const piece = (file: string, extra?: React.CSSProperties): React.CSSProperties => ({
    position: "absolute",
    left: DOMANG_X,
    top: DOMANG_Y,
    width: DOMANG_W,
    height: DOMANG_H,
    ...extra,
  });

  return (
    <AbsoluteFill style={{ fontFamily: "Arial, Helvetica, sans-serif", overflow: "hidden" }}>
      {/* Langit + rumput */}
      <div
        style={{
          position: "absolute",
          left: 0,
          right: 0,
          top: 0,
          height: 576,
          background: `linear-gradient(to bottom, ${SKY_TOP}, ${SKY_BOTTOM})`,
        }}
      />
      <div style={{ position: "absolute", left: 0, right: 0, top: 576, bottom: 0, background: GRASS }} />

      {/* Matahari */}
      <div
        style={{
          position: "absolute",
          left: 62,
          top: 52,
          width: 110,
          height: 110,
          borderRadius: 55,
          background: SUN,
          transform: `scale(${sunPulse})`,
        }}
      />

      {/* Awan */}
      <Cloud top={120} speed={0.55} offset={100} scale={1} />
      <Cloud top={180} speed={0.35} offset={900} scale={0.8} />

      {/* Bunting */}
      <div style={{ position: "absolute", left: 0, right: 0, top: 0, display: "flex", justifyContent: "space-evenly" }}>
        {["#E63946", "#FF9F43", "#FFD66B", "#8FD18B", "#4A90D9", "#9B7ED9", "#E63946", "#FF9F43"].map((c, i) => (
          <div
            key={i}
            style={{
              width: 0,
              height: 0,
              borderLeft: "26px solid transparent",
              borderRight: "26px solid transparent",
              borderTop: `46px solid ${c}`,
              transform: `rotate(${(5 * Math.sin((t * Math.PI * 2) / 2 + i * 0.7)).toFixed(2)}deg)`,
              transformOrigin: "50% 0",
            }}
          />
        ))}
      </div>

      {/* Konfeti jatuh berputar */}
      {Array.from({ length: 16 }).map((_, i) => {
        const speed = 2.2 + (i % 5) * 0.5;
        const y = ((frame * speed + i * 137) % 780) - 30;
        const x = (i * 97 + 53) % 1280;
        const rot = frame * (2 + (i % 4)) + i * 40;
        const size = 10 + (i % 3) * 3;
        return (
          <div
            key={i}
            style={{
              position: "absolute",
              left: x,
              top: y,
              width: size,
              height: size * 0.7,
              borderRadius: 4,
              background: CONFETTI_COLORS[i % CONFETTI_COLORS.length],
              transform: `rotate(${rot}deg)`,
            }}
          />
        );
      })}

      {/* Judul */}
      <div
        style={{
          position: "absolute",
          left: 0,
          right: 0,
          top: 30 + titleFloat,
          display: "flex",
          justifyContent: "center",
          transform: `scale(${titleScale})`,
          opacity: titleSpring,
        }}
      >
        <div
          style={{
            fontSize: 62,
            fontWeight: 900,
            color: RED,
            textShadow: "0 2px 0 #fff, 0 4px 14px rgba(0,0,0,0.18)",
            letterSpacing: 1,
          }}
        >
          Happy Birthday, Domang!
        </div>
      </div>

      {/* Balon "5" */}
      <div
        style={{
          position: "absolute",
          left: 905,
          top: 150 + balloonY,
          transform: `rotate(${balloonSway}deg)`,
          transformOrigin: "50% 0",
        }}
      >
        <div
          style={{
            width: 120,
            height: 140,
            borderRadius: "50%",
            background: RED,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            boxShadow: "0 8px 24px rgba(0,0,0,0.25)",
          }}
        >
          <span style={{ fontSize: 66, fontWeight: 900, color: "#fff" }}>5</span>
        </div>
        <div
          style={{
            margin: "-4px auto 0",
            width: 0,
            height: 0,
            borderLeft: "10px solid transparent",
            borderRight: "10px solid transparent",
            borderTop: `16px solid ${RED}`,
          }}
        />
        <div style={{ margin: "0 auto", width: 2, height: 130, background: DARK }} />
      </div>

      {/* Bunga di rumput */}
      {[
        { x: 150, c: "#FF8FB1" },
        { x: 1080, c: "#FFD66B" },
        { x: 1180, c: "#fff" },
      ].map((f, i) => (
        <div key={i} style={{ position: "absolute", left: f.x, top: 640 }}>
          <div style={{ margin: "0 auto", width: 4, height: 34, background: GREEN }} />
          <div
            style={{
              width: 26,
              height: 26,
              borderRadius: 13,
              background: f.c,
              marginTop: -42,
              marginLeft: -11,
            }}
          />
        </div>
      ))}

      {/* ===== DOMANG (cutout) ===== */}
      <div
        style={{
          position: "absolute",
          left: 0,
          top: 0,
          width: 1280,
          height: 720,
          transform: `translateY(${jumpY}px) scale(${scaleX}, ${scaleY})`,
          transformOrigin: "50% 100%",
        }}
      >
        <div style={piece("domang-body.png")}>
          <Img src={staticFile("domang-body.png")} style={{ width: "100%", height: "100%" }} />
        </div>
        <div
          style={piece("domang-armL.png", {
            transform: `rotate(${armLAngle}deg)`,
            transformOrigin: `${SHOULDER_L.x}px ${SHOULDER_L.y}px`,
          })}
        >
          <Img src={staticFile("domang-armL.png")} style={{ width: "100%", height: "100%" }} />
        </div>
        <div
          style={piece("domang-armR.png", {
            transform: `rotate(${armRAngle}deg)`,
            transformOrigin: `${SHOULDER_R.x}px ${SHOULDER_R.y}px`,
          })}
        >
          <Img src={staticFile("domang-armR.png")} style={{ width: "100%", height: "100%" }} />
        </div>
        <div
          style={piece("domang-head.png", {
            transform: `rotate(${headTilt}deg)`,
            transformOrigin: `${NECK.x}px ${NECK.y}px`,
          })}
        >
          <Img src={staticFile("domang-head.png")} style={{ width: "100%", height: "100%" }} />
        </div>
      </div>

      {/* Outro Like & Subscribe (detik 8-10) */}
      {frame >= 240 && (
        <div
          style={{
            position: "absolute",
            left: 0,
            right: 0,
            bottom: 24,
            display: "flex",
            justifyContent: "center",
            gap: 20,
            transform: `scale(${0.4 + 0.6 * outroSpring})`,
            opacity: outroSpring,
          }}
        >
          <div
            style={{
              background: RED,
              color: "#fff",
              borderRadius: 999,
              padding: "12px 30px",
              fontSize: 28,
              fontWeight: 800,
            }}
          >
            {"\u2665"} Like
          </div>
          <div
            style={{
              background: GREEN,
              color: "#fff",
              borderRadius: 999,
              padding: "12px 30px",
              fontSize: 28,
              fontWeight: 800,
            }}
          >
            Subscribe
          </div>
        </div>
      )}
    </AbsoluteFill>
  );
};
