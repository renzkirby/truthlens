export const COMMUNITY_REPORT_REASONS = [
   {
      value: "SPAM",
      label: "Spam or unwanted promotion",
      description: "Repeated messages, irrelevant ads, mass promotion, or disruptive posting.",
   },
   {
      value: "HARASSMENT",
      label: "Harassment or bullying",
      description: "Bullying, intimidation, repeated personal attacks, or groups targeting someone.",
   },
   {
      value: "HATE",
      label: "Hate or discrimination",
      description: "Abusive attacks based on protected or inherent traits, such as race, religion, sex, nationality, or disability.",
   },
   {
      value: "VIOLENCE_DANGEROUS",
      label: "Violence, threats, or dangerous content",
      description: "Threats of serious harm or encouraging others to commit violent or dangerous acts.",
      sensitive: true,
   },
   {
      value: "PRIVACY",
      label: "Sharing private information",
      description: "Private addresses, contact details, passwords, personal records, or other sensitive information.",
   },
   {
      value: "SEXUAL_EXPLOITATIVE",
      label: "Sexual or exploitative content",
      description: "Intimate material shared without consent, sexual exploitation, or seriously abusive sexual content.",
      sensitive: true,
   },
   {
      value: "IMPERSONATION_FRAUD",
      label: "Impersonation, scam, or fraud",
      description: "Pretending to be someone else, scams, deceptive links or offers, or attempts to steal money, passwords, or personal information.",
   },
   {
      value: "OTHER",
      label: "Others",
      description: "A concern about Community rules that does not fit the options above.",
   },
];
