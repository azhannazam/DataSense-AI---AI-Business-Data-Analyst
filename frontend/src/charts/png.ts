interface Parts {
  title: string;
  axis: string;
  note?: string;
  legend: { name: string; colour: string }[];
}

const FONT = "sans-serif";
const INK = "#16231f";
const MUTED = "#56655f";

/** Splits a text into lines that fit. A single word that is too long gets its own line. */
export function wrap(text: string, width: number, measure: (text: string) => number): string[] {
  const lines: string[] = [];
  for (const word of text.split(/\s+/).filter(Boolean)) {
    const longer = lines.length ? `${lines.at(-1)} ${word}` : word;
    if (lines.length && measure(longer) <= width) lines[lines.length - 1] = longer;
    else lines.push(word);
  }
  return lines;
}

/** Draws the chart's SVG with its title, legend and note onto a white canvas and saves it as a PNG. */
export async function downloadPng(svg: SVGSVGElement, { title, axis, note, legend }: Parts): Promise<void> {
  const { width, height } = svg.getBoundingClientRect();
  const copy = svg.cloneNode(true) as SVGSVGElement;
  copy.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  copy.setAttribute("width", String(width));
  copy.setAttribute("height", String(height));
  // Styles from the page do not reach an image, so the text ones are written into the copy.
  const originals = svg.querySelectorAll("text");
  copy.querySelectorAll("text").forEach((node, i) => {
    const style = getComputedStyle(originals[i]!);
    node.setAttribute("style", `font:${style.fontWeight} ${style.fontSize} ${FONT};fill:${style.fill}`);
  });
  const url = URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(copy)], { type: "image/svg+xml" }));
  try {
    const image = new Image();
    image.src = url;
    await image.decode();

    const canvas = document.createElement("canvas");
    const context = canvas.getContext("2d")!;
    const [pad, scale, inner] = [12, 2, width - 24];
    const fitted = (text: string, font: string) => {
      context.font = font;
      return wrap(text, inner, (t) => context.measureText(t).width);
    };
    // First work out where everything goes, then draw: changing the size of a canvas clears it.
    const draw: (() => void)[] = [];
    let y = 10;
    const write = (lines: string[], font: string, colour: string, step: number) => {
      for (const line of lines) {
        y += step;
        const at = y;
        draw.push(() => {
          context.font = font;
          context.fillStyle = colour;
          context.fillText(line, pad, at, inner);
        });
      }
    };
    write(fitted(title, `600 16px ${FONT}`), `600 16px ${FONT}`, INK, 20);
    if (legend.length) {
      context.font = `13px ${FONT}`;
      let x = pad;
      y += 22;
      for (const { name, colour } of legend) {
        const needed = Math.min(inner, 18 + context.measureText(name).width);
        if (x > pad && x + needed > width - pad) [x, y] = [pad, y + 20];
        const [left, at] = [x, y];
        draw.push(() => {
          context.fillStyle = colour;
          context.fillRect(left, at - 10, 12, 12);
          context.font = `13px ${FONT}`;
          context.fillStyle = INK;
          context.fillText(name, left + 18, at, inner - 18);
        });
        x += needed + 16;
      }
    }
    if (axis) write([axis], `12px ${FONT}`, MUTED, 20);
    y += 6;
    const top = y;
    draw.push(() => context.drawImage(image, 0, top, width, height));
    y += height;
    if (note) write(fitted(note, `13px ${FONT}`), `13px ${FONT}`, MUTED, 18);
    y += 12;

    canvas.width = Math.round(width * scale);
    canvas.height = Math.round(y * scale);
    context.scale(scale, scale);
    context.fillStyle = "#ffffff";
    context.fillRect(0, 0, width, y);
    draw.forEach((step) => step());

    const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, "image/png"));
    if (!blob) throw new Error("The image could not be created.");
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = `${
      title
        .replace(/[^\p{L}\p{N}]+/gu, "-")
        .replace(/^-|-$/g, "")
        .toLowerCase() || "chart"
    }.png`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  } finally {
    URL.revokeObjectURL(url);
  }
}
