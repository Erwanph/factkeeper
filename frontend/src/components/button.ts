const SHAPE =
  "inline-flex min-h-11 cursor-pointer items-center gap-2 border px-4 font-medium aria-disabled:cursor-default aria-disabled:opacity-60";

/** The three weights a button can have. Only one on a page is filled. */
export const BUTTON = {
  main: `${SHAPE} border-stamp bg-stamp text-paper`,
  plain: `${SHAPE} border-rule bg-paper text-ink hover:border-stamp hover:text-stamp`,
  wrong: `${SHAPE} border-rule bg-paper text-red hover:border-red`,
};

export const FIELD = "min-h-11 border border-rule bg-paper px-3 text-ink";
