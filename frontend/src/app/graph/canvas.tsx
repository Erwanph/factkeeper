"use client";

import { MultiDirectedGraph } from "graphology";
import forceAtlas2 from "graphology-layout-forceatlas2";
import { useEffect, useEffectEvent, useRef } from "react";
import Sigma from "sigma";
import type { PrimitivesDeclaration } from "sigma/primitives";
import { layerDashed, pathCurved, pathLine } from "sigma/rendering";
import type { Graph } from "@/lib/schema";

type Dot = {
  x: number;
  y: number;
  size: number;
  label: string;
  value: boolean;
};
type Line = { approved: boolean };
type Dim = { isDim: boolean };
type Renderer = Sigma<Dot, Line, object, Dim, Dim, object, typeof PRIMITIVES>;

// Lines of facts that a person approved have dashes longer than any line, so they look solid.
const PRIMITIVES = {
  edges: {
    paths: [pathLine(), pathCurved()],
    variables: { dash: { type: "number", default: 4 } },
    layers: [
      layerDashed({
        dashSize: { attribute: "dash", default: 4, mode: "pixels" },
        gapSize: { value: 4, mode: "pixels" },
        gapColor: 0,
        align: 0,
      }),
    ],
  },
} as const satisfies PrimitivesDeclaration;

/** Things as dots and facts as lines. Nothing moves when the day changes, only what is visible. */
export default function Canvas({
  graph,
  shown,
  chosen,
  onChoose,
  onLook,
  onOpen,
}: {
  graph: Graph;
  shown: Set<string>;
  chosen: number | null;
  onChoose: (thing: number | null) => void;
  onLook: (fact: string | null) => void;
  onOpen: (fact: string) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const renderer = useRef<Renderer>(null);
  const choose = useEffectEvent(onChoose);
  const look = useEffectEvent(onLook);
  const open = useEffectEvent(onOpen);

  useEffect(() => {
    if (!box.current) return;
    const made = draw(graph, box.current);
    renderer.current = made;
    made.on("clickNode", ({ node }) => (node.startsWith("F") ? open(node) : choose(Number(node))));
    made.on("clickEdge", ({ edge }) => open(edge));
    made.on("enterNode", ({ node }) => node.startsWith("F") && look(node));
    made.on("leaveNode", () => look(null));
    made.on("enterEdge", ({ edge }) => look(edge));
    made.on("leaveEdge", () => look(null));
    made.on("clickStage", () => choose(null));
    const dark = matchMedia("(prefers-color-scheme: dark)");
    const repaint = () => made.setStyles(styles(palette(made.getContainer())));
    dark.addEventListener("change", repaint);
    return () => {
      dark.removeEventListener("change", repaint);
      made.kill();
    };
  }, [graph]);

  useEffect(() => {
    if (renderer.current) show(renderer.current, shown, chosen);
  }, [graph, shown, chosen]);

  const camera = () => renderer.current?.getCamera();
  return (
    <div className="relative h-full">
      <div
        ref={box}
        role="img"
        aria-label={`${graph.things.length} things and the facts that connect them. The list has the same facts.`}
        className="h-full"
      />
      <div className="absolute right-2 bottom-2 flex gap-1">
        <Zoom name="Zoom out" sign="−" act={() => camera()?.zoomOut()} />
        <Zoom name="Zoom in" sign="+" act={() => camera()?.zoomIn()} />
      </div>
    </div>
  );
}

const Zoom = ({ name, sign, act }: { name: string; sign: string; act: () => void }) => (
  <button
    type="button"
    aria-label={name}
    onClick={act}
    className="size-11 cursor-pointer border border-rule bg-paper font-mono text-lg hover:border-stamp hover:text-stamp"
  >
    {sign}
  </button>
);

function draw(graph: Graph, container: HTMLElement): Renderer {
  return new Sigma<Dot, Line, object, Dim, Dim, object, typeof PRIMITIVES>(
    layOut(graph),
    container,
    {
      primitives: PRIMITIVES,
      styles: styles(palette(container)),
      customNodeState: { isDim: false },
      customEdgeState: { isDim: false },
      settings: {
        enableEdgeEvents: true,
        itemSizesReference: "screen",
        // Scrolling moves the page. With Ctrl it zooms, and a hint says so.
        gestureTarget: "shared",
        labelDensity: 0.8,
        labelRenderedSizeThreshold: 5,
        minCameraRatio: 0.1,
        maxCameraRatio: 2,
        stagePadding: 40,
      },
    },
  );
}

/** Each thing and each value gets a place. The same facts always give the same picture. */
function layOut({ things, links }: Graph) {
  const picture = new MultiDirectedGraph<Dot, Line>();
  const add = (key: string, label: string, value: boolean) => {
    const turn = picture.order * 2.4; // a spiral, so that no two start in the same place
    const far = Math.sqrt(picture.order + 1);
    const place = { x: far * Math.cos(turn), y: far * Math.sin(turn) };
    picture.addNode(key, { ...place, size: 4, label, value });
  };
  for (const { id, name } of things) add(String(id), name, false);
  for (const { handle, subject, object, value, approved } of links) {
    if (object === null) add(handle, value ?? "", true);
    const end = object === null ? handle : String(object);
    picture.addDirectedEdgeWithKey(handle, String(subject), end, { approved });
  }
  picture.updateEachNodeAttributes((node, dot) => ({
    ...dot,
    size: dot.value ? 3 : Math.min(16, 4 + 2 * Math.sqrt(picture.degree(node))),
  }));
  // Tried on graphs of 35 to 1,500 facts: with less gravity, small groups drift so far apart that
  // the dots of each one cover their own line.
  const large = picture.order > 500;
  forceAtlas2.assign(picture, {
    iterations: large ? 80 : 300,
    settings: {
      ...forceAtlas2.inferSettings(picture),
      strongGravityMode: true,
      gravity: 1,
      scalingRatio: 10,
      slowDown: 1,
      barnesHutOptimize: large,
    },
  });
  return picture;
}

type Palette = Record<"ink" | "faded" | "rule" | "stamp" | "paper", string>;

/** WebGL wants plain colours, and the theme picks its own for light and dark. */
function palette(container: HTMLElement): Palette {
  const probe = container.appendChild(document.createElement("span"));
  const read = (name: keyof Palette) => {
    probe.style.color = `var(--${name})`;
    return getComputedStyle(probe).color;
  };
  const colours: Palette = {
    ink: read("ink"),
    faded: read("faded"),
    rule: read("rule"),
    stamp: read("stamp"),
    paper: read("paper"),
  };
  probe.remove();
  return colours;
}

const FONT = '"IBM Plex Sans Variable", system-ui, sans-serif';

const styles = ({
  ink,
  faded,
  rule,
  stamp,
  paper,
}: Palette): Parameters<Renderer["setStyles"]>[0] => ({
  nodes: {
    x: { attribute: "x" },
    y: { attribute: "y" },
    size: { attribute: "size" },
    color: (dot, { isDim }) => (isDim ? rule : dot.value ? faded : ink),
    label: { attribute: "label" },
    labelColor: ink,
    labelFont: FONT,
    labelSize: 13,
    labelPosition: "below",
    // A value can be half a sentence, so it only shows its text under the pointer.
    labelVisibility: (dot, { isHovered, isHighlighted, isDim }) => {
      if (isHovered || (isHighlighted && !dot.value)) return "visible";
      return dot.value || isDim ? "hidden" : "auto";
    },
    visibility: { whenState: "isHidden", then: "hidden", else: "visible" },
    backdropVisibility: {
      whenState: "isHovered",
      then: "visible",
      else: "hidden",
    },
    backdropColor: paper,
    backdropBorderColor: rule,
    backdropBorderWidth: 1,
    backdropPadding: 4,
    depth: { whenState: ["isHovered"], then: "topNodes", else: "nodes" },
    cursor: "pointer",
  },
  edges: {
    size: (line) => (line.approved ? 4 : 2),
    dash: (line) => (line.approved ? 100_000 : 4),
    color: (line, { isDim }) => (isDim ? rule : line.approved ? stamp : faded),
    path: "line",
    parallelPath: "curved",
    visibility: { whenState: "isHidden", then: "hidden", else: "visible" },
    depth: {
      whenState: ["isHovered", "isHighlighted"],
      then: "topEdges",
      else: "edges",
    },
    cursor: "pointer",
  },
});

/** Hide what did not count on the day, and fade what has nothing to do with the chosen thing. */
function show(renderer: Renderer, shown: Set<string>, chosen: number | null) {
  const picture = renderer.getGraph();
  const seen = new Set<string>();
  const near = new Set<string>();
  picture.forEachEdge((fact, _, source, target) => {
    const isHidden = !shown.has(fact);
    const isNear = chosen !== null && [source, target].includes(String(chosen));
    if (!isHidden) {
      for (const end of [source, target]) {
        seen.add(end);
        if (isNear) near.add(end);
      }
    }
    const isDim = chosen !== null && !isNear;
    renderer.setEdgeState(fact, { isHidden, isHighlighted: isNear, isDim });
  });
  picture.forEachNode((node) => {
    const isNear = near.has(node);
    renderer.setNodeState(node, {
      isHidden: !seen.has(node),
      isHighlighted: isNear,
      isDim: chosen !== null && !isNear,
    });
  });
}
