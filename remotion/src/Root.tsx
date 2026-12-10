import React from 'react';
import {Composition, CalculateMetadataFunction} from 'remotion';
import {Storyboard, StoryboardProps} from './Storyboard';

const defaults: StoryboardProps = {
  fps: 30,
  width: 1080,
  height: 1920,
  brand: 'Brand',
  shots: [{n: 1, seconds: 3, on_screen: 'Storyboard'}],
};

// The length of the video is the sum of the shots' seconds, whatever the props say.
const calculate: CalculateMetadataFunction<StoryboardProps> = ({props}) => {
  const frames = props.shots.reduce((sum, s) => sum + Math.max(1, Math.round(s.seconds * props.fps)), 0);
  return {durationInFrames: Math.max(1, frames), fps: props.fps, width: props.width, height: props.height};
};

export const Root: React.FC = () => (
  <Composition
    id="Storyboard"
    component={Storyboard}
    durationInFrames={90}
    fps={defaults.fps}
    width={defaults.width}
    height={defaults.height}
    defaultProps={defaults}
    calculateMetadata={calculate}
  />
);
