// Original vector geometry extracted from Alfa-Bank's official 2023 logo PDF:
// https://alfabank.servicecdn.ru/site-upload/5b/5f/837/alfa-additional-logo_en_red.pdf
// The RGB values in that PDF are 0.937, 0.192, 0.141 (approximately #EF3124).
export function AlfaMark({ className = "" }: { className?: string }) {
  return (
    <svg
      className={`alfa-mark ${className}`}
      style={{ color: "#EF3124" }}
      viewBox="0 0 96.2 151.583"
      aria-hidden="true"
      focusable="false"
      fill="currentColor"
    >
      <g transform="translate(0 151.583) scale(1 -1)">
        <path
          transform="translate(34.3569 87.0798)"
          d="M0 0L13.493 40.104H13.993L26.736 0ZM31.229 47.507C28.486 55.687 25.325 62.148 14.493 62.148C3.66 62.148 .295 55.713-2.591 47.507L-32.358-37.105H-12.618L-5.747-16.991H32.233L38.605-37.105H59.594Z"
        />
        <path d="M0 0H96.2V19.99H0Z" />
      </g>
    </svg>
  );
}
