"""Shared public description of Community restriction capabilities.

Authorization still lives in the real Community endpoints. This module is only the
single public description used by Standing and the Community Guidelines.
"""


COMMUNITY_RESTRICTION_CAPABILITIES = {
    "available": (
        ("READ_COMMUNITY", "Read Community discussions and partner publications"),
        ("USE_VERIFY", "Use Verify"),
        ("REPORT_SAFETY", "Report unsafe Community content"),
        ("VIEW_STANDING", "View Community Standing"),
        ("REQUEST_ELIGIBLE_REVIEW", "Ask for a review when available"),
        ("DELETE_ELIGIBLE_OWN_CONTENT", "Delete your own content when allowed"),
        ("WITHDRAW_EXISTING_PARTICIPATION", "Remove an existing like or vote"),
        ("UNFOLLOW", "Unfollow users or Partners"),
    ),
    "unavailable": (
        ("CREATE_DISCUSSION", "Create a discussion"),
        ("COMMENT_REPLY", "Comment or reply"),
        ("SUBMIT_EVIDENCE", "Submit evidence"),
        ("EDIT_CONTRIBUTION", "Edit Community content"),
        ("ADD_OR_CHANGE_VOTE", "Add or change a vote"),
        ("LIKE", "Add a like"),
        ("FOLLOW", "Follow users or Partners"),
        ("PUBLISH_PARTNER_CONTENT", "Create, edit or publish partner posts and articles"),
    ),
}


def restriction_capabilities_payload():
    return {
        group: [
            {"code": code, "label": label}
            for code, label in entries
        ]
        for group, entries in COMMUNITY_RESTRICTION_CAPABILITIES.items()
    }
