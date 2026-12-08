"use client";

import { useEffect, useId, useImperativeHandle, useMemo, useRef, useState, type CSSProperties, type Ref } from "react";
import { attach, type Actor, type LookTarget, type Reaction } from "./engine";
import { drawFace, LIGHTS, poseFor, type Mood } from "./face";
import { SHAPES, type ShapeName } from "./shapes";

export interface CharacterHandle {
  /** Play a reaction now, or a random one. */
  react(kind?: Reaction): void;
  /** Watch something (page coordinates, or a function that returns them), or `null` for the pointer. */
  lookAt(target: LookTarget): void;
  /** Hold the head at a fixed turn in degrees, or `null` to let it move again. */
  turnTo(turn: { yaw: number; pitch: number } | null): void;
}

export interface BotCharacterProps {
  shape: ShapeName;
  /** Body colour, any CSS colour. */
  color: string;
  mood?: Mood;
  /** Show the online light (the status). */
  light?: boolean;
  /** Width and height in pixels. Leave it out to size with CSS. */
  size?: number;
  /** Follow the pointer with its eyes. */
  track?: boolean;
  /** React when hovered. */
  reacts?: boolean;
  /** How much it drifts and glances when idle, 0 to 1. */
  life?: number;
  /** Accessible name. Without one the character is decorative and hidden from screen readers. */
  label?: string;
  className?: string;
  style?: CSSProperties;
  ref?: Ref<CharacterHandle>;
}

/**
 * One bot character. The server draws its resting face; in the browser it comes alive
 * (see engine.ts). Changes of mood and shape happen during a blink.
 */
export function BotCharacter({
  shape,
  color,
  mood = "ready",
  light = true,
  size,
  track = false,
  reacts = false,
  life = 1,
  label,
  className,
  style,
  ref,
}: BotCharacterProps) {
  const maskId = `bot-eyes-${useId().replace(/[^\w-]/g, "")}`;
  // The first look is drawn once; after that the engine owns the face, so React never
  // repaints it mid-animation.
  const [first] = useState(() => ({ shape, mood, small: size !== undefined && size <= 44 }));
  const drawing = useMemo(() => drawFace(SHAPES[first.shape], poseFor(first.mood), { small: first.small }), [first]);
  const [lx, ly] = SHAPES[first.shape].light;
  const lightR = first.small ? 11 : 7.5;

  const svg = useRef<SVGSVGElement>(null);
  const eyeLeft = useRef<SVGPathElement>(null);
  const eyeRight = useRef<SVGPathElement>(null);
  const body = useRef<SVGGElement>(null);
  const outline = useRef<SVGPathElement>(null);
  const lamp = useRef<SVGCircleElement>(null);
  const ring = useRef<SVGCircleElement>(null);
  const halo = useRef<SVGCircleElement>(null);
  const actor = useRef<Actor | null>(null);
  const settings = useRef({ shape, mood, track, reacts, life });
  settings.current = { shape, mood, track, reacts, life };

  useEffect(() => {
    const a = attach(
      {
        svg: svg.current!,
        eyes: [eyeLeft.current!, eyeRight.current!],
        body: body.current!,
        shape: outline.current!,
        light: lamp.current!,
        ring: ring.current!,
        halo: halo.current!,
      },
      settings.current,
    );
    actor.current = a;
    return () => {
      a.detach();
      actor.current = null;
    };
  }, []);

  useEffect(() => {
    actor.current?.update({ shape, mood, track, reacts, life });
  }, [shape, mood, track, reacts, life]);

  useImperativeHandle(
    ref,
    () => ({
      react: (kind) => actor.current?.react(kind),
      lookAt: (target) => actor.current?.lookAt(target),
      turnTo: (turn) => actor.current?.turnTo(turn),
    }),
    [],
  );

  const hidden = light ? undefined : "none";
  return (
    <svg
      ref={svg}
      viewBox="-8 -12 116 116"
      width={size}
      height={size}
      className={className}
      style={style}
      role={label ? "img" : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
      focusable="false"
    >
      <defs>
        <mask id={maskId} maskUnits="userSpaceOnUse" x="-20" y="-20" width="140" height="140">
          <rect x="-20" y="-20" width="140" height="140" fill="#fff" />
          <path ref={eyeLeft} d={drawing.eyes[0]} fill="#000" />
          <path ref={eyeRight} d={drawing.eyes[1]} fill="#000" />
          <circle ref={halo} cx={lx} cy={ly} r={lightR * 1.48} fill="#000" display={hidden} />
        </mask>
      </defs>
      <g ref={body} transform={drawing.body}>
        <path ref={outline} d={SHAPES[first.shape].d} fill={color} mask={`url(#${maskId})`} />
        <circle ref={ring} cx={lx} cy={ly} r={lightR} fill="none" strokeWidth={1.6} opacity={0} style={{ stroke: LIGHTS[first.mood].color }} display={hidden} />
        <circle ref={lamp} cx={lx} cy={ly} r={lightR} style={{ fill: LIGHTS[first.mood].color }} display={hidden} />
      </g>
    </svg>
  );
}
