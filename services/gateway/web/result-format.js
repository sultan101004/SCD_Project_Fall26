export const formatter = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });

const goals = {
  portfolio: "Portfolio",
  course_project: "Course project",
  startup: "Startup",
};

export const verdicts = {
  GO: ["GO", "positive"],
  PIVOT: ["PIVOT", "warning"],
  "NO-GO": ["NO-GO", "negative"],
  INSUFFICIENT_EVIDENCE: ["INSUFFICIENT EVIDENCE", "warning"],
};

export function describeProfile(profile) {
  return `${goals[profile.goal]} · ${formatter.format(profile.available_hours)} build hours available`;
}
