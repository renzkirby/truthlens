"""Versioned Community Guidelines registry used by Safety review and public UI."""

from copy import deepcopy

COMMUNITY_POLICY_TITLE = "TruthLens Community Guidelines"

_RULES_V1_0_AND_V1_1 = (
    {
        "code": "SPAM_DECEPTIVE_CONDUCT",
        "title": "Spam and Deceptive Conduct",
        "description": (
            "Repetitive or disruptive spam, scams, deceptive promotion, phishing, "
            "or conduct intended to manipulate participation on TruthLens."
        ),
    },
    {
        "code": "HARASSMENT_TARGETED_ABUSE",
        "title": "Harassment and Targeted Abuse",
        "description": (
            "Bullying, sustained personal attacks, targeted abuse, or coordinated "
            "harassment directed at an identifiable person or group."
        ),
    },
    {
        "code": "HATEFUL_DISCRIMINATORY_CONDUCT",
        "title": "Hateful or Discriminatory Conduct",
        "description": (
            "Dehumanizing, degrading, or abusive attacks based on protected or "
            "intrinsic characteristics."
        ),
    },
    {
        "code": "THREATS_DANGEROUS_CONDUCT",
        "title": "Threats and Dangerous Conduct",
        "description": (
            "Credible threats, incitement, or encouragement of serious physical "
            "harm or dangerous conduct."
        ),
    },
    {
        "code": "PRIVACY_PERSONAL_INFORMATION",
        "title": "Privacy and Personal Information",
        "description": (
            "Sharing non-public personal information, credentials, or other "
            "sensitive information in a way that creates a privacy or safety risk."
        ),
    },
    {
        "code": "SEXUAL_EXPLOITATIVE_CONTENT",
        "title": "Sexual or Exploitative Content",
        "description": (
            "Non-consensual intimate material, sexual exploitation, or other "
            "serious sexually abusive content."
        ),
    },
    {
        "code": "IMPERSONATION_FRAUD",
        "title": "Impersonation and Fraud",
        "description": (
            "Malicious impersonation, identity deception, scams, or fraudulent "
            "conduct intended to mislead or harm others."
        ),
    },
)

_RULES_V1_2 = (
    {
        **_RULES_V1_0_AND_V1_1[0],
        "description": (
            "Repeated or disruptive spam, scams, deceptive promotions, phishing, "
            "or behavior intended to manipulate participation on TruthLens."
        ),
        "examples": [
            "Repeated irrelevant promotion or disruptive repeated messages.",
            "Phishing links or offers designed to obtain money or account details.",
        ],
        "boundary": (
            "A single relevant link or good-faith promotion is not automatically spam."
        ),
    },
    {
        **_RULES_V1_0_AND_V1_1[1],
        "description": (
            "Bullying, repeated personal attacks, targeted abuse, or coordinated "
            "harassment against a person or group."
        ),
        "examples": [
            "Repeated targeted insults or intimidation.",
            "Encouraging others to repeatedly target one person.",
        ],
        "boundary": (
            "Disagreement, criticism, or challenging a claim is not automatically harassment."
        ),
    },
    {
        **_RULES_V1_0_AND_V1_1[2],
        "description": (
            "Dehumanizing, degrading, or abusive attacks against people because of "
            "protected or intrinsic characteristics, such as race, religion, "
            "nationality, sex, or disability."
        ),
        "examples": [
            "Dehumanizing attacks aimed at people because of a protected or personal characteristic.",
            "Abusive calls to exclude or mistreat people because of such a characteristic.",
        ],
        "boundary": (
            "Discussing identity, public policy, or a group's views is not automatically a violation."
        ),
    },
    {
        **_RULES_V1_0_AND_V1_1[3],
        "description": (
            "Credible threats, incitement, or encouragement of serious physical harm "
            "or dangerous conduct."
        ),
        "examples": [
            "A credible threat of serious physical harm.",
            "Encouraging people to carry out serious violence or dangerous acts.",
        ],
        "boundary": (
            "Reporting on or discussing violent events is not automatically dangerous conduct."
        ),
    },
    {
        **_RULES_V1_0_AND_V1_1[4],
        "description": (
            "Sharing non-public addresses, contact details, passwords, private "
            "records, or other sensitive information in a way that creates a privacy or safety risk."
        ),
        "examples": [
            "Posting a non-public home address, password, or private personal record.",
            "Sharing sensitive personal details in a way that creates a safety risk.",
        ],
    },
    {
        **_RULES_V1_0_AND_V1_1[5],
        "description": (
            "Non-consensual intimate material, sexual exploitation, or other "
            "seriously abusive sexual content."
        ),
        "examples": [
            "Sharing non-consensual intimate material.",
            "Content that sexually exploits or seriously abuses another person.",
        ],
    },
    {
        **_RULES_V1_0_AND_V1_1[6],
        "description": (
            "Malicious impersonation, identity deception, scams, or other fraudulent "
            "conduct intended to mislead or harm people."
        ),
        "examples": [
            "Pretending to be another person or organization to deceive people.",
            "Using a false identity or deceptive offer to obtain money or personal information.",
        ],
        "boundary": (
            "Clearly identified parody or commentary is not automatically impersonation."
        ),
    },
)

_REPORTING_NOTE_V1_0_AND_V1_1 = (
    "A report reason is an intake signal for Platform Safety. It does not "
    "itself determine whether a Community Guidelines violation occurred."
)

_VERIFICATION_BOUNDARY_V1_0_AND_V1_1 = (
    "Disagreement about whether a factual claim is fact, fake, misleading, "
    "satire, or unverified is not by itself a Community Safety violation. "
    "Those questions belong to TruthLens verification and professional "
    "adjudication workflows."
)

_REPORTING_NOTE_V1_2 = (
    "The report reason tells Platform Safety what the reporter is concerned about. "
    "Platform Staff can also flag discussions directly for Safety review. "
    "Neither a report nor a Staff flag proves that a Community rule was broken."
)

_VERIFICATION_BOUNDARY_V1_2 = (
    "If you think a factual claim is wrong, use Verify or submit evidence. "
    "A disagreement about whether a claim is Fact, Fake, Misleading, Satire, "
    "or Unverified is not by itself a Community Safety violation. "
    "Professional fact-checking decisions remain separate from Safety decisions."
)

_ACCOUNT_ENFORCEMENT_V1_1 = {
    "overview": (
        "After Platform Safety confirms a Community Guidelines violation "
        "and removes the content, it may separately issue an account-level "
        "warning or restrict Community contribution access. Account action "
        "is not automatic and is decided by a qualified human reviewer."
    ),
    "actions": [
        {
            "code": "WARNING",
            "title": "Warning",
            "description": (
                "An educational account action that does not restrict "
                "Community access. A warning remains in Safety history and "
                "may be considered by a human reviewer if later violations "
                "require an account-level decision."
            ),
        },
        {
            "code": "TEMPORARY_RESTRICTION",
            "title": "Temporary Community restriction",
            "description": (
                "Temporarily prevents new or edited Community contributions. "
                "The affected user can still read Community content, report "
                "unsafe content, use TruthLens verification, review the "
                "decision, and withdraw eligible existing contributions."
            ),
        },
        {
            "code": "INDEFINITE_RESTRICTION",
            "title": "Indefinite Community restriction",
            "description": (
                "Restricts Community contribution access without an automatic "
                "end date. It does not disable the TruthLens account, "
                "verification features, reporting, or separately authorized "
                "professional Partner Workspace access."
            ),
        },
    ],
    "decision_factors": (
        "Platform Safety may consider the severity and context of the "
        "confirmed violation and relevant upheld Safety history. There is "
        "no fixed strike count or automatic escalation ladder."
    ),
    "automation_boundary": (
        "Report counts, Trust Score, Community votes, AI verdicts, and AI "
        "recommendations do not automatically issue account restrictions."
    ),
    "review_right": (
        "The affected user can request one review of an account action. "
        "The restriction remains in effect while review is pending. "
        "Warnings and expired temporary restrictions can also be reviewed "
        "to correct the historical record."
    ),
    "reporting_while_restricted": (
        "A Community restriction does not prevent the affected user from "
        "reporting unsafe Community content."
    ),
    "ban_evasion": (
        "Deliberately using another account to evade an active Community "
        "restriction is prohibited. Automated cross-account ban-evasion "
        "detection is not part of this version."
    ),
    "profile_reporting_limitation": (
        "Community Safety reporting in this version covers discussions, "
        "comments, and evidence submissions. Profile-specific reporting is "
        "not yet supported."
    ),
}
_ACCOUNT_ENFORCEMENT_V1_2 = deepcopy(_ACCOUNT_ENFORCEMENT_V1_1)
_ACCOUNT_ENFORCEMENT_V1_2["actions"] = [
    {
        "code": "WARNING",
        "title": "Warning",
        "description": (
            "A warning does not restrict Community access. If another violation is "
            "confirmed later, a human reviewer may consider a warning that has not "
            "been withdrawn."
        ),
    },
    {
        "code": "TEMPORARY_RESTRICTION",
        "title": "Temporary Community restriction",
        "description": (
            "Temporarily prevents you from creating or editing Community content. "
            "You can still read discussions, use Verify, report unsafe content, "
            "and ask for a review when available. See the list below for other "
            "actions you can still take."
        ),
    },
    {
        "code": "INDEFINITE_RESTRICTION",
        "title": "Indefinite Community restriction",
        "description": (
            "Prevents you from creating or editing Community content with no automatic "
            "end date. You can still use Verify, read discussions, report content, "
            "and use any Partner Workspace access you already have. Platform Safety "
            "can review or lift this restriction."
        ),
    },
]
_ACCOUNT_ENFORCEMENT_V1_2.update(
    {
        "overview": (
            "After Platform Safety confirms a Community rule was broken and removes "
            "the content, a human reviewer may separately issue a warning or limit "
            "Community participation. This is a separate decision and is not automatic."
        ),
        "decision_factors": (
            "Platform Safety may consider how serious the confirmed violation was, "
            "its context, and relevant past Safety decisions that remain in effect. "
            "There is no fixed number of violations that automatically triggers "
            "a restriction, and penalties do not automatically increase."
        ),
        "automation_boundary": (
            "The number of reports, Trust Score, Community votes, AI verdicts, and AI "
            "recommendations do not automatically trigger account restrictions."
        ),
        "review_right": (
            "You can ask for one review of your warning or restriction when available. "
            "An active restriction stays in place while the review is pending. "
            "Eligible warnings and expired temporary restrictions can also be reviewed."
        ),
        "reporting_while_restricted": (
            "You can still report unsafe Community content while restricted."
        ),
        "ban_evasion": (
            "Do not deliberately use another account to avoid an active Community "
            "restriction. TruthLens does not automatically detect this across accounts."
        ),
        "profile_reporting_limitation": (
            "Community members can report discussions, comments, and evidence. "
            "Reporting a user profile directly is not supported in this version."
        ),
    }
)


_PUBLIC_EXPLANATION_V1_2 = {
    "process_steps": [
        {
            "title": "Report or Staff flag",
            "description": (
                "A Community member reports content, or Platform Staff flags a discussion "
                "directly for Safety review."
            ),
        },
        {
            "title": "Human review",
            "description": "Platform Safety checks the content and its context.",
        },
        {
            "title": "Content decision",
            "description": "Platform Safety decides whether a Community rule was broken.",
        },
        {
            "title": "Separate account decision",
            "description": (
                "If content is removed, a human reviewer may separately decide whether "
                "a warning or Community restriction is needed."
            ),
        },
    ],
    "content_reconsideration": (
        "If you believe your content was removed by mistake, you can ask Platform "
        "Safety to review an eligible removal once. The content stays removed "
        "while the review is pending."
    ),
    "account_action_review": (
        "If you disagree with a warning or restriction, you can ask Platform Safety "
        "to review it. This is separate from asking for your content to be restored."
    ),
    "immediate_safety_note": (
        "If someone is in immediate danger, contact local emergency services or appropriate authorities. "
        "TruthLens is not an emergency service."
    ),
    # Versioned policy text must not change when the live Standing contract changes.
    "restriction_capabilities": {
        "available": [
            {"code": "READ_COMMUNITY", "label": "Read Community discussions"},
            {"code": "USE_VERIFY", "label": "Use Verify"},
            {"code": "REPORT_SAFETY", "label": "Report unsafe Community content"},
            {"code": "VIEW_STANDING", "label": "View Community Standing"},
            {"code": "REQUEST_ELIGIBLE_REVIEW", "label": "Ask for a review when available"},
            {"code": "DELETE_ELIGIBLE_OWN_CONTENT", "label": "Delete your own content when allowed"},
            {"code": "WITHDRAW_EXISTING_PARTICIPATION", "label": "Remove an existing like or vote"},
            {"code": "UNFOLLOW", "label": "Unfollow users or Partners"},
        ],
        "unavailable": [
            {"code": "CREATE_DISCUSSION", "label": "Create a discussion"},
            {"code": "COMMENT_REPLY", "label": "Comment or reply"},
            {"code": "SUBMIT_EVIDENCE", "label": "Submit evidence"},
            {"code": "EDIT_CONTRIBUTION", "label": "Edit Community content"},
            {"code": "ADD_OR_CHANGE_VOTE", "label": "Add or change a vote"},
            {"code": "LIKE", "label": "Add a like"},
            {"code": "FOLLOW", "label": "Follow users or Partners"},
        ],
    },
}

# Keep this version independent of future live capability changes.
_PUBLIC_EXPLANATION_V1_3 = deepcopy(_PUBLIC_EXPLANATION_V1_2)
_PUBLIC_EXPLANATION_V1_3["process_steps"][0]["description"] = (
    "A Community member reports a discussion, comment, evidence, partner post "
    "or article, or Platform Staff flags a discussion directly for Safety review."
)
_PUBLIC_EXPLANATION_V1_3["process_steps"][3]["description"] = (
    "For personally owned content, a human reviewer may separately decide "
    "whether a warning or Community restriction is needed. Institutional "
    "publication removals do not automatically penalize individual publishers."
)
_PUBLIC_EXPLANATION_V1_3["content_reconsideration"] = (
    "An eligible content owner may request one review of a removal. For a partner "
    "publication, a current eligible Organization Administrator represents the "
    "organization. Content stays removed while review is pending. Reversing a "
    "removal does not undo withdrawal or other visibility restrictions."
)
_PUBLIC_EXPLANATION_V1_3["restriction_capabilities"]["available"][0]["label"] = (
    "Read Community discussions and partner publications"
)
_PUBLIC_EXPLANATION_V1_3["restriction_capabilities"]["unavailable"].append(
    {"code": "PUBLISH_PARTNER_CONTENT", "label": "Create, edit or publish partner posts and articles"}
)
_PUBLIC_EXPLANATION_V1_3["partner_publishing"] = (
    "Partner posts and articles are published by eligible organizations, not "
    "automatically verified by TruthLens. The publishing organization is "
    "responsible for the content, attribution and permission to use material. "
    "Personal comments remain the responsibility of their authors. Members may "
    "report their own organization's publications only if they did not personally "
    "publish them. Reports involving their "
    "own organization or their previous publishing work do not earn personal "
    "reputation credit. Institutional removals are distinct from partnership "
    "actions and personal Community restrictions."
)
_ACCOUNT_ENFORCEMENT_V1_3 = deepcopy(_ACCOUNT_ENFORCEMENT_V1_2)
_ACCOUNT_ENFORCEMENT_V1_3["overview"] += (
    " Institutional publication removal does not itself establish a personal "
    "violation by the publishing member."
)
_ACCOUNT_ENFORCEMENT_V1_3["profile_reporting_limitation"] = (
    "Community members can report discussions, comments, evidence, partner posts "
    "and articles, and comments on them. Reporting a user profile directly "
    "is not supported in this version."
)
for _action in _ACCOUNT_ENFORCEMENT_V1_3["actions"]:
    _action["description"] = _action["description"].replace(
        "read discussions", "read Community discussions and partner publications"
    )


COMMUNITY_POLICY_VERSIONS = {
    "1.0": {
        "published_on": "2026-11-14",
        "summary": "Introduced the current Community Safety rules and reporting boundary.",
        "rules": _RULES_V1_0_AND_V1_1,
        "reporting_note": _REPORTING_NOTE_V1_0_AND_V1_1,
        "verification_boundary": _VERIFICATION_BOUNDARY_V1_0_AND_V1_1,
        "account_enforcement": None,
        "public_explanation": None,
    },
    "1.1": {
        "published_on": "2026-11-15",
        "summary": (
            "Added transparent human-decided Community warnings, contribution "
            "restrictions, Standing, and review rights."
        ),
        "rules": _RULES_V1_0_AND_V1_1,
        "reporting_note": _REPORTING_NOTE_V1_0_AND_V1_1,
        "verification_boundary": _VERIFICATION_BOUNDARY_V1_0_AND_V1_1,
        "account_enforcement": _ACCOUNT_ENFORCEMENT_V1_1,
        "public_explanation": None,
    },
    "1.2": {
        "published_on": "2026-11-29",
        "summary": (
            "Clarified how reporting, human review, account actions, restrictions, "
            "and review options work, with simple examples and safety guidance."
        ),
        "rules": _RULES_V1_2,
        "reporting_note": _REPORTING_NOTE_V1_2,
        "verification_boundary": _VERIFICATION_BOUNDARY_V1_2,
        "account_enforcement": _ACCOUNT_ENFORCEMENT_V1_2,
        "public_explanation": _PUBLIC_EXPLANATION_V1_2,
    },
    "1.3": {
        "published_on": "2026-11-29",
        "summary": "Extended Community Safety guidance to partner posts, articles and their comments.",
        "rules": deepcopy(_RULES_V1_2),
        "reporting_note": _REPORTING_NOTE_V1_2 + (
            " Partner posts, articles and their comments can also be reported."
        ),
        "verification_boundary": _VERIFICATION_BOUNDARY_V1_2 + (
            " Partner publications are distinct from institutionally published professional fact-checks."
        ),
        "account_enforcement": _ACCOUNT_ENFORCEMENT_V1_3,
        "public_explanation": _PUBLIC_EXPLANATION_V1_3,
    },
}

COMMUNITY_POLICY_VERSION = "1.3"
COMMUNITY_VIOLATIONS = COMMUNITY_POLICY_VERSIONS[COMMUNITY_POLICY_VERSION]["rules"]

COMMUNITY_VIOLATION_CHOICES = tuple(
    (item["code"], item["title"]) for item in COMMUNITY_VIOLATIONS
)
_COMMUNITY_VIOLATION_BY_CODE = {
    item["code"]: item for item in COMMUNITY_VIOLATIONS
}


def get_community_violation(code):
    return _COMMUNITY_VIOLATION_BY_CODE.get(code)


def community_policy_supports_account_enforcement(version):
    """Return whether a published Guidelines version authorizes account actions."""

    selected_version = str(version or "").strip()
    version_record = COMMUNITY_POLICY_VERSIONS.get(selected_version)
    return bool(
        version_record
        and version_record.get("account_enforcement") is not None
    )


def community_policy_payload(version=None):
    selected_version = str(version or COMMUNITY_POLICY_VERSION).strip()
    version_record = COMMUNITY_POLICY_VERSIONS.get(selected_version)
    if version_record is None:
        return None

    return {
        "title": COMMUNITY_POLICY_TITLE,
        "version": selected_version,
        "published_on": version_record["published_on"],
        "summary": version_record["summary"],
        "reporting_note": version_record["reporting_note"],
        "verification_boundary": version_record["verification_boundary"],
        "rules": [deepcopy(item) for item in version_record["rules"]],
        "account_enforcement": deepcopy(version_record["account_enforcement"]),
        "public_explanation": deepcopy(version_record["public_explanation"]),
        "versions": [
            {
                "version": item_version,
                "published_on": item["published_on"],
                "summary": item["summary"],
                "current": item_version == COMMUNITY_POLICY_VERSION,
            }
            for item_version, item in reversed(
                tuple(COMMUNITY_POLICY_VERSIONS.items())
            )
        ],
    }
