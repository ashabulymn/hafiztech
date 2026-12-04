import { Composition } from "remotion";
import { DomangTemplate } from "./DomangTemplate";
import { DomangBirthday } from "./DomangBirthday";
import { BirthdayShortText } from "./BirthdayShortText";
import { BalloonBounceShort } from "./BalloonBounceShort";
import { KaraokeShort } from "./KaraokeShort";
import { S1E1Intro, S1E1Karaoke, S1E1Outro } from "./S1E1V5";

export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition
        id="DomangTemplate"
        component={DomangTemplate}
        durationInFrames={270} // 9 detik @ 30fps
        fps={30}
        width={1280}
        height={720}
        defaultProps={{
          title: "Domang's World",
          subtitle: "Meet Domang!",
          lowerThird: "Domang \u2022 Tesso Nilo",
          caption: "Look! A red balloon!",
          outro: "Like & Subscribe!",
        }}
      />
      <Composition
        id="DomangBirthday"
        component={DomangBirthday}
        durationInFrames={300} // 10 detik @ 30fps
        fps={30}
        width={1280}
        height={720}
      />
      <Composition
        id="BirthdayShortText"
        component={BirthdayShortText}
        durationInFrames={240} // 10 detik @ 24fps (bukan 300: 300 frame @24fps = 12,5 dtk)
        fps={24}
        width={720}
        height={1280}
      />
      <Composition
        id="BalloonBounceShort"
        component={BalloonBounceShort}
        durationInFrames={510} // 17 detik @ 30fps — Blender Short
        fps={30}
        width={1080}
        height={1920}
      />
      <Composition
        id="KaraokeShort"
        component={KaraokeShort}
        durationInFrames={300} // default 10 detik @ 30fps — durasi nyata
        // dihitung dari props.durationSec lewat calculateMetadata
        fps={30}
        width={720}
        height={1280}
        defaultProps={{
          words: [],
          durationSec: 10,
          fps: 30,
          width: 720,
          height: 1280,
        }}
        calculateMetadata={({ props }) => {
          const p = props as { durationSec?: number; fps?: number };
          const durSec = p.durationSec ?? 10;
          const fps = p.fps ?? 30;
          return {
            durationInFrames: Math.max(30, Math.ceil(durSec * fps)),
          };
        }}
      />
      <Composition
        id="KaraokeLongform"
        component={KaraokeShort}
        durationInFrames={450} // default 30 detik @ 15fps — durasi nyata
        // dihitung dari props.durationSec lewat calculateMetadata.
        // 5 Des 2026 — long-form: komposisi HORIZONTAL (1280x720 @ 15fps)
        // yang memakai komponen KaraokeShort yang sama; tipografi diskala
        // dari props.width di dalam komponen. Render 1280x720 lalu
        // di-upscale ffmpeg saat burn (app/karaoke.py) — JANGAN render
        // vertikal untuk video landscape.
        fps={15}
        width={1280}
        height={720}
        defaultProps={{
          words: [],
          durationSec: 30,
          fps: 15,
          width: 1280,
          height: 720,
        }}
        calculateMetadata={({ props }) => {
          const p = props as { durationSec?: number; fps?: number };
          const durSec = p.durationSec ?? 30;
          const fps = p.fps ?? 15;
          return {
            durationInFrames: Math.max(15, Math.ceil(durSec * fps)),
          };
        }}
      />
      <Composition
        id="S1E1Intro"
        component={S1E1Intro}
        durationInFrames={120} // 4.0 detik @ 30fps — logo sting v5
        fps={30}
        width={1920}
        height={1080}
      />
      <Composition
        id="S1E1Karaoke"
        component={S1E1Karaoke}
        durationInFrames={12984} // 432.8 detik @ 30fps — v4 [4.0s .. 436.792s] + karaoke
        fps={30}
        width={1920}
        height={1080}
      />
      <Composition
        id="S1E1Outro"
        component={S1E1Outro}
        durationInFrames={600} // 20 detik @ 30fps — end-screen plate v5
        fps={30}
        width={1920}
        height={1080}
      />
    </>
  );
};
