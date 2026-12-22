/** Who runs compeior, for the legal pages. Public values, set where the site
 * is built. Until all are set (the date last, once somebody qualified has read
 * the pages) every legal page says it is a draft, and
 * scripts/stripe_setup.py --live refuses to call the account ready. */
const values = {
  entity: process.env.NEXT_PUBLIC_LEGAL_ENTITY?.trim(),
  address: process.env.NEXT_PUBLIC_LEGAL_ADDRESS?.trim(),
  jurisdiction: process.env.NEXT_PUBLIC_LEGAL_JURISDICTION?.trim(),
  supportEmail: process.env.NEXT_PUBLIC_SUPPORT_EMAIL?.trim(),
  effective: process.env.NEXT_PUBLIC_LEGAL_EFFECTIVE_DATE?.trim(),
};

export const LEGAL = {
  entity: values.entity || "[company name]",
  address: values.address || "[registered address]",
  jurisdiction: values.jurisdiction || "[country or state]",
  supportEmail: values.supportEmail || "[support email]",
  effective: values.effective || "[date]",
};

export const LEGAL_READY = Object.values(values).every(Boolean);
