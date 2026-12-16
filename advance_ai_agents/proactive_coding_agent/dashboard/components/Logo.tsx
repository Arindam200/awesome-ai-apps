// The Proactive Agent mascot: a little orange window with a face, built as a real 3D box
// in CSS (six faces) so it can turn its head and look around. Styles: `.mascot` in globals.css.

/** Slices stacked front to back to give the flat hat some thickness. */
const HAT_SLICES = [-2, -1, 0, 1, 2];

function Hat() {
  return (
    <svg viewBox="0 0 12 8">
      <path d="M1.700 6C1.900 2.800 4.600.6 8.600 1.300c.8.150 1.500.6 1.900 1.200-1.500.2-2.100 1.300-1.700 3.500z" fill="#dc2626" />
      <path d="M6.200 6C6.500 3.700 7.600 2.200 10.500 2.500c-1.500.2-2.100 1.300-1.700 3.500z" fill="#b91c1c" />
      <rect x=".6" y="5.300" width="9.400" height="2.200" rx="1.100" fill="#ffffff" />
      <rect x=".6" y="6.500" width="9.400" height="1" rx=".5" fill="#e5e7eb" />
      <circle cx="10.700" cy="2.300" r="1.200" fill="#ffffff" />
    </svg>
  );
}

export function Logo() {
  return (
    <span className="mascot" aria-hidden="true">
      <span className="mascot-stage"><span className="mascot-rig">
        <span className="m-hat">
          {HAT_SLICES.map((z) => (
            <span key={z} className="m-hat-slice" style={{ transform: `translateZ(${z * 0.7}em)` }}><Hat /></span>
          ))}
        </span>
        <span className="m-face m-back" />
        <span className="m-face m-left" />
        <span className="m-face m-right" />
        <span className="m-face m-top" />
        <span className="m-face m-bottom" />
        <span className="m-face m-front">
          <svg viewBox="0 0 14 11" shapeRendering="crispEdges">
            <rect width="14" height="11" fill="#f97316" />
            <rect width="14" height="1" fill="#fb923c" />
            <rect width="1" height="11" fill="#fb923c" />
            <rect x="13" width="1" height="11" fill="#ea580c" />
            <rect y="10" width="14" height="1" fill="#ea580c" />
            <rect x="2" y="1" width="1" height="1" fill="#9a3412" />
            <rect x="4" y="1" width="1" height="1" fill="#9a3412" />
            <rect x="6" y="1" width="1" height="1" fill="#9a3412" />
            <rect x="1" y="3" width="12" height="7" fill="#141414" />
            <rect className="m-eye" x="4" y="5" width="1.500" height="3" fill="#ffffff" />
            <rect className="m-eye" x="8.500" y="5" width="1.500" height="3" fill="#ffffff" />
          </svg>
        </span>
      </span></span>
    </span>
  );
}
