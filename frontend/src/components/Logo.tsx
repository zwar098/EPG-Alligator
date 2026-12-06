/** The app's mark: an alligator's head on a green tile. The same drawing is the browser tab icon
 * (index.html). */
export const LOGO_PATHS = (
  <>
    <rect width="32" height="32" rx="7" fill="#2f9a5a" />
    {/* upper jaw and head, with the eye bump */}
    <path
      d="M4 19.6C4.4 16.2 6.3 13.6 8.6 12.6 9.6 10.4 12.6 10 13.9 11.8 17.2 11.7 23 12.4 26.6 13.2 28.4 13.6 28.8 15.5 27.2 16L13 17.1C10 17.3 7 18.4 4 19.6Z"
      fill="#e8f8e6"
    />
    {/* teeth, showing in the open mouth */}
    <path d="M15.3 16.9l1 1.7 1-1.85zM19.3 16.6l1 1.7 1-1.85zM23.3 16.3l.9 1.6.9-1.75zM17.4 19l1-1.5 1 1.5zM21.4 19l1-1.5 1 1.5z" fill="#ffffff" />
    {/* lower jaw */}
    <path d="M4 21.3C7 19.8 10 19 13 18.95H25.4C27 19 27.1 20.8 25.6 21.1 21 22.2 15 23.3 10.5 23.4 7.5 23.4 5.2 22.7 4 21.3Z" fill="#e8f8e6" />
    <circle cx="11" cy="12.7" r="1.15" fill="#163a25" />
    <circle cx="26.1" cy="14.2" r=".5" fill="#163a25" />
  </>
);

export default function Logo({ size = 22 }: { size?: number }) {
  return (
    <svg className="brand-mark" width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      {LOGO_PATHS}
    </svg>
  );
}
