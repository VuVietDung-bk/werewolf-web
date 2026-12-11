export const ROOM_NAME_MAX = 20
export const DISPLAY_NAME_MAX = 20

// Count Unicode code points, like the API. Native maxlength counts UTF-16
// units, so inputs allow twice this length and clamp their controlled value.
export const nameLength = (value: string) => Array.from(value.normalize('NFC')).length
export const limitName = (value: string, maximum: number) => Array.from(value.normalize('NFC')).slice(0, maximum).join('')
