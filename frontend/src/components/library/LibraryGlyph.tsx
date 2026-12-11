export default function LibraryGlyph({
  kind = 'book',
  size = 20,
}: {
  kind?: 'book' | 'file' | 'empty'
  size?: number
}) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {kind === 'book' ? (
        <>
          <path d="M3 4h7l2 2 2-2h7v15h-7l-2 2-2-2H3z" />
          <path d="M12 6v15M6 8h3M6 12h3M15 8h3M15 12h3" />
        </>
      ) : kind === 'file' ? (
        <>
          <path d="M6 3h8l4 4v14H6zM14 3v5h4M9 12h6M9 16h6" />
        </>
      ) : (
        <>
          <path d="M3 14l3-9h12l3 9v6H3zM3 14h6l1 3h4l1-3h6" />
        </>
      )}
    </svg>
  )
}
