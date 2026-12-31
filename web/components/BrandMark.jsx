export default function BrandMark({ size = 20 }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      aria-hidden="true"
      className="brand-mark"
    >
      <rect x="2" y="2" width="20" height="20" rx="5" fill="#F4F4F5" />
      <path
        d="M7.25 14.5L10.5 11.25L13 13.75L16.75 9.5"
        stroke="#09090B"
        strokeWidth="1.9"
        strokeLinecap="square"
        strokeLinejoin="miter"
      />
      <rect x="15.25" y="7.75" width="2.5" height="2.5" fill="#09090B" />
      <rect x="6.25" y="14.75" width="2.25" height="2.25" fill="#09090B" />
    </svg>
  );
}
