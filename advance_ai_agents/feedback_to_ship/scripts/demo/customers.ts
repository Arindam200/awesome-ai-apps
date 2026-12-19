/**
 * Fictional customers of "Acme Tasks", a made-up project-management SaaS. All domains use the
 * reserved `.example` TLD so no address can belong to a real person or company.
 */
export interface DemoCustomer {
  readonly accountId: string;
  readonly company: string;
  readonly plan: "free" | "pro" | "enterprise";
  readonly email: string;
  readonly github: string | null;
  readonly discord: string | null;
}

type Row = [company: string, plan: DemoCustomer["plan"], person: string, github: boolean, discord: boolean];

const ROWS: readonly Row[] = [
  ["Northwind Logistics", "enterprise", "maya.chen", true, true],
  ["Bluefin Health", "enterprise", "omar.haddad", false, true],
  ["Kestrel Bank", "enterprise", "lena.fischer", true, false],
  ["Orbit Media", "enterprise", "raj.patel", false, true],
  ["Juniper Retail", "pro", "sofia.rossi", true, true],
  ["Cobalt Studio", "pro", "dev.okafor", true, true],
  ["Tidewater Labs", "pro", "amara.nwosu", false, true],
  ["Pinecrest Legal", "pro", "jonas.berg", false, false],
  ["Granite Robotics", "pro", "kai.tanaka", true, true],
  ["Lumen Analytics", "pro", "priya.iyer", true, false],
  ["Harbor Coffee", "pro", "tom.walsh", false, true],
  ["Fable Games", "pro", "yuki.mori", true, true],
  ["Atlas Freight", "pro", "carlos.mendez", false, true],
  ["Quill Publishing", "free", "nina.petrov", false, true],
  ["Sparrow Design", "free", "liam.obrien", true, true],
  ["Maple Tutors", "free", "chloe.martin", false, true],
  ["Zephyr Bikes", "free", "ali.rahman", true, true],
  ["Ember Bakery", "free", "grace.kim", false, true],
  ["Vertex Climbing", "free", "noah.schmidt", true, false],
  ["Moss & Fern", "free", "isla.brown", false, true],
  ["Comet Labs", "free", "arjun.nair", true, true],
  ["Willow Yoga", "free", "emma.dubois", false, true],
  ["Rivet Makers", "free", "felix.wagner", true, true],
  ["Saffron Kitchen", "free", "zara.ahmed", false, true],
  ["Nimbus Weather", "free", "oscar.lund", true, true],
  ["Bramble Books", "free", "mia.costa", false, true],
  ["Delta Rowing", "free", "ethan.clark", true, false],
  ["Opal Jewelry", "free", "hana.sato", false, true],
  ["Pixel Pals", "free", "leo.garcia", true, true],
  ["Echo Podcasts", "free", "ruby.adams", false, true],
];

function slug(company: string): string {
  return company
    .toLowerCase()
    .replace(/&/g, "and")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/(^-|-$)/g, "");
}

export const DEMO_CUSTOMERS: readonly DemoCustomer[] = ROWS.map(
  ([company, plan, person, github, discord], i) => {
    const handle = person.replace(".", "_");
    return {
      accountId: `acct_${String(i + 1).padStart(3, "0")}`,
      company,
      plan,
      email: `${person}@${slug(company)}.example`,
      github: github ? `${handle}-dev` : null,
      discord: discord ? handle : null,
    };
  },
);
