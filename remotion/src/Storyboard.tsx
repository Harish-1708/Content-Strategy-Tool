import React from 'react';
import {AbsoluteFill, Img, Sequence, interpolate, spring, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';

export type Shot = {
  n: number;
  seconds: number;
  on_screen: string;
  // a file inside the public folder (the stills the brand may use, fetched by the Python side); none = a plain card
  still?: string;
};

export type StoryboardProps = {
  fps: number;
  width: number;
  height: number;
  brand: string;
  shots: Shot[];
};

const ShotView: React.FC<{shot: Shot; frames: number}> = ({shot, frames}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  // a slow zoom over the still (the same 1.0 -> 1.15 the ffmpeg draft uses), a spring-in for the line
  const zoom = interpolate(frame, [0, frames], [1, 1.15], {extrapolateRight: 'clamp'});
  const rise = spring({frame, fps, config: {damping: 200}});
  return (
    <AbsoluteFill style={{backgroundColor: '#1c1c24'}}>
      {shot.still ? (
        <AbsoluteFill style={{transform: `scale(${zoom})`}}>
          <Img src={staticFile(shot.still)} style={{width: '100%', height: '100%', objectFit: 'cover'}} />
        </AbsoluteFill>
      ) : null}
      <AbsoluteFill style={{justifyContent: 'flex-end', alignItems: 'center', paddingBottom: '22%'}}>
        <div
          style={{
            transform: `translateY(${(1 - rise) * 60}px)`,
            opacity: rise,
            background: 'rgba(0,0,0,0.55)',
            color: 'white',
            fontFamily: 'Helvetica, Arial, sans-serif',
            fontWeight: 700,
            fontSize: 64,
            lineHeight: 1.2,
            padding: '24px 32px',
            textAlign: 'center',
            maxWidth: '86%',
            whiteSpace: 'pre-wrap',
          }}
        >
          {shot.on_screen}
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};

export const Storyboard: React.FC<StoryboardProps> = ({shots, fps}) => {
  let from = 0;
  return (
    <AbsoluteFill style={{backgroundColor: '#1c1c24'}}>
      {shots.map((shot) => {
        const frames = Math.max(1, Math.round(shot.seconds * fps));
        const start = from;
        from += frames;
        return (
          <Sequence key={shot.n} from={start} durationInFrames={frames} name={`shot ${shot.n}`}>
            <ShotView shot={shot} frames={frames} />
          </Sequence>
        );
      })}
    </AbsoluteFill>
  );
};
