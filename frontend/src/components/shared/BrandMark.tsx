interface BrandMarkProps {
  size?: 'sm' | 'md'
}

export function BrandMark({ size = 'sm' }: BrandMarkProps) {
  const iconSize = size === 'sm' ? 18 : 22
  const boxClass =
    size === 'sm'
      ? 'flex size-8 shrink-0 items-center justify-center rounded-[6px] border border-champagne/40 bg-sidebar-surface'
      : 'flex size-10 shrink-0 items-center justify-center rounded-[6px] border border-champagne/40 bg-sidebar-surface'

  return (
    <div className={boxClass}>
      <svg
        width={iconSize}
        height={iconSize}
        viewBox="0 0 24 24"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        aria-hidden="true"
      >
        <path
          d="M5.5 4H12.5C14.7091 4 16.5 5.79086 16.5 8C16.5 10.2091 14.7091 12 12.5 12H5.5M5.5 12H13.5C15.9853 12 18 14.0147 18 16.5C18 18.9853 15.9853 21 13.5 21H5.5V4Z"
          stroke="#F3EFE5"
          strokeWidth="1.75"
          strokeLinejoin="round"
        />
        <path
          d="M9.5 8H12.5"
          stroke="#C5AE83"
          strokeWidth="1.75"
          strokeLinecap="round"
        />
        <path
          d="M9.5 16.5L11.5 18.5L15.2 14.6"
          stroke="#C5AE83"
          strokeWidth="1.85"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    </div>
  )
}
