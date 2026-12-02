// Text that looks like a conflict and is not a complete block at the start of a line.
export const shift = 1 << 7;
export const compare = shift >= 7 && shift <= 700;

// <<<<<<< HEAD
// =======
// >>>>>>> topic

  <<<<<<< HEAD
  =======
  >>>>>>> topic

<<<<<<<< too long
========
>>>>>>>> too long

<<<<<< too short
=======
>>>>>> too short

// An opening marker with nothing that closes it, and a divider with nothing that opens it.
<<<<<<< HEAD
export const unclosed = 1;
=======
export const alone = `
=======
`;

export const banner = "=======";
