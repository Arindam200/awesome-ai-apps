/** Each part of the mark with the gradient it is painted in. The gradients live in the icon sprite. */
const PARTS = [
  [
    "ship-rear",
    "M19.4 9.4C14.4 12 13.2 15.4 13.2 18.4H19.4V30.9Q14.7 30.6 10 29.9C7 29.9 5.6 27.8 5.6 24.6C5.6 17.6 10.6 10.5 19.4 9.4Z",
  ],
  [
    "ship-front",
    "M40 4C33.9 7.1 32.4 11.2 32.4 14.8H40V29.6Q34.2 30.6 28.4 30.9C24.7 30.9 23 28.3 23 24.5C23 13.7 29.1 5.3 40 4Z",
  ],
  ["ship-hull", "M2.8 32.2Q24.2 37.1 45.6 32.1C43 37.5 38.2 43 31.2 43H11.8C6.4 43 2.8 39.4 2.8 32.2Z"],
] as const;

/** The mark: two quote marks, for what users say, that are also the sails of a ship. */
export function Ship({ size, className }: { size: number; className?: string }) {
  return (
    <svg
      className={className}
      viewBox="0 0 48 48"
      width={size}
      height={size}
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {PARTS.map(([paint, path]) => (
        <path key={paint} d={path} fill={`url(#${paint})`} stroke={`url(#${paint})`} />
      ))}
    </svg>
  );
}
