/** A drawn sample roof, seen from above. Decoration only. */
export function RoofPicture() {
  const roofLines = Array.from({ length: 9 }, (_, i) => i)
  return (
    <svg
      className="roof-picture"
      viewBox="0 0 600 460"
      preserveAspectRatio="xMidYMid slice"
      aria-hidden="true"
    >
      <rect width="600" height="460" fill="#8a9b63" />
      <g fill="#7c8d58">
        <ellipse cx="95" cy="350" rx="48" ry="16" transform="rotate(28 95 350)" />
        <ellipse cx="160" cy="400" rx="44" ry="22" transform="rotate(15 160 400)" />
        <ellipse cx="305" cy="38" rx="42" ry="11" transform="rotate(-25 305 38)" />
      </g>
      <path d="m50 25 153-27 15 86-153 34z" fill="#b89f80" />
      <path d="m115 109 370-50 35 260-150 40-100 100-120-90z" fill="#4c5835" />
      <path d="m402 330 80-20 20 150H415z" fill="#c9c6bf" />
      <path d="m74 109 356-63 21 119-356 63z" fill="#a39f98" />
      <path d="m95 228 356-63 21 119-119 21-70-49-49 70-118 21z" fill="#7f7a75" />
      <path d="m283 256-49 70 18 102 59-11z" fill="#98938c" />
      <path d="m283 256 70 49 18 102-60 10z" fill="#75716d" />
      <g stroke="#0002">
        {roofLines.map((i) => (
          <path key={i} d={`m${76 + i * 2.1} ${121 + i * 12} 356-63`} />
        ))}
      </g>
      <g fill="none" stroke="#fff" strokeWidth="6">
        <path d="m74 109 356-63 42 238-119 21 18 102-119 21-18-102-118 21zM95 228l356-63M234 326l49-70 70 49M283 256l28 161" />
      </g>
      <g fill="none" strokeWidth="3">
        <path d="m74 109 356-63M116 347l118-21 18 102M371 407l-18-102 119-21" stroke="#0f8a4b" />
        <path d="m95 228 356-63M283 256l28 161" stroke="#d9262c" />
        <path d="m234 326 49-70 70 49" stroke="#1463d8" strokeDasharray="6 4" />
        <path d="m74 109 42 238M430 46l42 238M252 428l119-21" stroke="#7d2fbf" strokeDasharray="12 4 3 4" />
      </g>
      <g fill="#fff" stroke="#1b1d1a" strokeWidth="2">
        {[
          [74, 109], [430, 46], [451, 165], [472, 284], [353, 305], [371, 407],
          [311, 417], [252, 428], [234, 326], [116, 347], [95, 228], [283, 256],
        ].map(([cx, cy]) => (
          <circle key={`${cx} ${cy}`} cx={cx} cy={cy} r="4" />
        ))}
      </g>
      <g fill="#36562a">
        <circle cx="500" cy="25" r="46" />
        <circle cx="25" cy="440" r="48" />
        <circle cx="585" cy="118" r="40" />
      </g>
      <g fill="#557d39">
        <circle cx="492" cy="20" r="28" />
        <circle cx="20" cy="445" r="28" />
        <circle cx="580" cy="115" r="22" />
      </g>
    </svg>
  )
}
