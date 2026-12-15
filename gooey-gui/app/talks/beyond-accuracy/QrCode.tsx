import qrcode from "qrcode-generator";
import { useMemo } from "react";

// the quiet zone the QR spec asks for, in modules
const QUIET = 4;

/** A QR code drawn as one SVG path, generated in the browser (no network). */
export function QrCode({ value, label }: { value: string; label: string }) {
  const { size, d } = useMemo(() => {
    const qr = qrcode(0, "M");
    qr.addData(value);
    qr.make();
    const count = qr.getModuleCount();
    let path = "";
    for (let r = 0; r < count; r++) {
      for (let c = 0; c < count; c++) {
        if (qr.isDark(r, c)) path += `M${c} ${r}h1v1h-1z`;
      }
    }
    return { size: count, d: path };
  }, [value]);
  return (
    <svg
      className="talk-qr"
      viewBox={`${-QUIET} ${-QUIET} ${size + QUIET * 2} ${size + QUIET * 2}`}
      role="img"
      aria-label={label}
      shapeRendering="crispEdges"
    >
      <path d={d} />
    </svg>
  );
}
