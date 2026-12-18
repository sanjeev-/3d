// Dolly, the mascot: a pixel-art sheep in sunglasses (DOLLY_DESIGN_SYSTEM.md section 7).
// Hovering the logo starts a "dolly shot": the sheep walks in place (two leg frames, a 1px bob) while the scenery
// scrolls past behind it in two parallax layers, like a camera tracking alongside. Still under reduced motion.

// K ink outline · W wool · F face · G glasses · H glint · M marigold cheek
const BODY = [
  "....KKK..KKK.........",
  "...KWWWKKWWWKK...FF..",
  "..KWWWWWWWWWWWK.FFFF.",
  ".KWWWWWWWWWWWWWKFFFFF",
  "KKWWWWWWWWWWWWWGGGGGG",
  "KWWWWWWWWWWWWWKGHGGHG",
  "KWWWWWWWWWWWWWKFFFFFF",
  ".KWWWWWWWWWWWWKFFFMF.",
  "..KWWWWWWWWWWK.FFFF..",
  "...KKKKKKKKKKKK......",
]
const LEGS_A = ["...K.K.....K.K.......", "...K..K....K..K......", "..KK..KK..KK..KK....."];
const LEGS_B = ["....KK......KK.......", "....KK......KK.......", "...KKK.....KKK......."];

const COLORS: Record<string, string> = {
  K: "var(--ink)", W: "#FFFFFF", F: "var(--lead)", G: "var(--ink)", H: "#FFFFFF", M: "var(--marigold)",
};

function Pixels({ rows, y0 = 0 }: { rows: string[]; y0?: number }) {
  const rects = [];
  for (let y = 0; y < rows.length; y++)
    for (let x = 0; x < rows[y].length; x++) {
      const c = rows[y][x];
      if (c !== ".") rects.push(<rect key={`${x}-${y}`} x={x} y={y + y0} width={1.02} height={1.02} fill={COLORS[c]} />);
    }
  return <>{rects}</>;
}

export function SheepSprite({ px = 4 }: { px?: number }) {
  const w = 21, h = BODY.length + LEGS_A.length;
  return (
    <svg className="sheep" viewBox={`0 0 ${w} ${h}`} width={w * px} height={h * px} shapeRendering="crispEdges"
      role="img" aria-label="Dolly, a pixel sheep in sunglasses">
      <g className="sheep-body"><Pixels rows={BODY} /></g>
      <g className="legs legs-a"><Pixels rows={LEGS_A} y0={BODY.length} /></g>
      <g className="legs legs-b"><Pixels rows={LEGS_B} y0={BODY.length} /></g>
    </svg>
  );
}

// Scenery tiles: 48 px wide, drawn twice side by side so a -50% translate loops seamlessly.
function Scenery({ width, height, px }: { width: number; height: number; px: number }) {
  const tile = 48, tiles = Math.ceil(width / (tile * px)) + 1;
  const ground = height / px - 3;
  const far = [], near = [];
  for (let t = 0; t < tiles * 2; t++) {
    const o = t * tile;
    far.push(<rect key={`h${t}`} x={o + 6} y={ground - 6} width={14} height={1} fill="var(--chalk)" />,
             <rect key={`h2${t}`} x={o + 9} y={ground - 7} width={8} height={1} fill="var(--chalk)" />,
             <rect key={`c${t}`} x={o + 30} y={ground - 15} width={7} height={1} fill="var(--chalk)" />,
             <rect key={`c2${t}`} x={o + 32} y={ground - 16} width={3} height={1} fill="var(--chalk)" />);
    near.push(<rect key={`f${t}`} x={o + 4} y={ground - 4} width={1} height={4} fill="var(--pencil)" />,
              <rect key={`f2${t}`} x={o + 28} y={ground - 4} width={1} height={4} fill="var(--pencil)" />,
              <rect key={`r${t}`} x={o + 4} y={ground - 3} width={25} height={1} fill="var(--pencil)" />,
              <rect key={`g${t}`} x={o + 14} y={ground - 1} width={1} height={1} fill="var(--lead)" />,
              <rect key={`g2${t}`} x={o + 40} y={ground - 1} width={2} height={1} fill="var(--lead)" />);
  }
  const vw = width / px, vh = height / px;
  return (
    <svg className="scenery" viewBox={`0 0 ${vw} ${vh}`} width={width} height={height} shapeRendering="crispEdges" aria-hidden="true">
      <g className="layer far" style={{ ["--shift" as string]: `-${tiles * tile}px` }}>{far}</g>
      <g className="layer near" style={{ ["--shift" as string]: `-${tiles * tile}px` }}>{near}</g>
      <rect x={0} y={ground} width={vw} height={1} fill="var(--chalk)" />
    </svg>
  );
}

/** The logo: sheep on a strip of scenery. Hover (or focus) to roll the dolly shot. */
export default function DollyLogo({ px = 3, width = 120, label, scenery = true }:
  { px?: number; width?: number; label?: string; scenery?: boolean }) {
  const h = (13 + 3) * px;
  return (
    <span className="dolly-logo" tabIndex={-1}>
      <span className="stage" style={{ width: scenery ? width : 21 * px, height: h }}>
        {scenery && <Scenery width={width} height={h} px={px} />}
        <span className="actor" style={{ left: scenery ? (width - 21 * px) / 2 : 0, bottom: 2 * px }}>
          <SheepSprite px={px} />
        </span>
      </span>
      {label && <span className="wordmark">{label}</span>}
    </span>
  );
}
