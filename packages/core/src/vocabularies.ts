// Controlled vocabularies for the Indian legal system.
// Ported unchanged from the prototype (src/lib/types.ts) — these were already
// correct and are load-bearing for job posting, discovery filters, and
// lawyer verification.

export const LEGAL_CATEGORIES = [
  'Civil Law',
  'Criminal Law',
  'Family Law',
  'Property Law',
  'Corporate & Commercial',
  'Labour & Employment',
  'Tax Law',
  'Intellectual Property',
  'Consumer Protection',
  'Banking & Finance',
  'Environmental Law',
  'Cyber Law',
  'Constitutional Law',
  'Immigration',
  'Arbitration & Mediation',
  'Other',
] as const;

export const ASSISTANCE_TYPES = [
  'Legal Consultation',
  'Court Representation',
  'Document Drafting',
  'Legal Notice',
  'Contract Review',
  'Dispute Resolution',
  'Compliance Advisory',
  'Due Diligence',
  'Other',
] as const;

export const LANGUAGES = [
  'English',
  'Hindi',
  'Bengali',
  'Tamil',
  'Telugu',
  'Marathi',
  'Gujarati',
  'Kannada',
  'Malayalam',
  'Punjabi',
  'Urdu',
  'Odia',
] as const;

export const INDIAN_CITIES = [
  'Mumbai',
  'Delhi',
  'Bangalore',
  'Hyderabad',
  'Chennai',
  'Kolkata',
  'Pune',
  'Ahmedabad',
  'Jaipur',
  'Lucknow',
  'Chandigarh',
  'Kochi',
  'Indore',
  'Nagpur',
  'Bhopal',
  'Patna',
  'Guwahati',
  'Thiruvananthapuram',
] as const;

export const BAR_COUNCILS = [
  'Bar Council of India',
  'Bar Council of Maharashtra and Goa',
  'Bar Council of Delhi',
  'Bar Council of Tamil Nadu',
  'Bar Council of Karnataka',
  'Bar Council of Andhra Pradesh',
  'Bar Council of Telangana',
  'Bar Council of West Bengal',
  'Bar Council of Gujarat',
  'Bar Council of Kerala',
  'Bar Council of Rajasthan',
  'Bar Council of Uttar Pradesh',
  'Bar Council of Punjab and Haryana',
  'Bar Council of Madhya Pradesh',
] as const;

export type LegalCategory = (typeof LEGAL_CATEGORIES)[number];
export type AssistanceType = (typeof ASSISTANCE_TYPES)[number];
export type Language = (typeof LANGUAGES)[number];
export type IndianCity = (typeof INDIAN_CITIES)[number];
export type BarCouncil = (typeof BAR_COUNCILS)[number];
