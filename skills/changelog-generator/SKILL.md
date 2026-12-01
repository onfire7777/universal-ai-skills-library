---
name: changelog-generator
description: Automatically creates user-facing changelogs from git commits by analyzing commit history, categorizing changes, and transforming technical commits into clear, customer-friendly release notes. Turns hours of manual changelog writing into minutes of automated generation.
---

# Changelog Generator

This skill transforms technical git commits into polished, user-friendly changelogs that your customers and users will actually understand and appreciate.

## When to Use This Skill

- Preparing release notes for a new version
- Creating weekly or monthly product update summaries
- Documenting changes for customers
- Writing changelog entries for app store submissions
- Generating update notifications
- Creating internal release documentation
- Maintaining a public changelog/product updates page

## What This Skill Does

1. **Scans Git History**: Analyzes commits from a specific time period or between versions
2. **Categorizes Changes**: Groups commits into logical categories (features, improvements, bug fixes, breaking changes, security)
3. **Translates Technical → User-Friendly**: Converts developer commits into customer language
4. **Formats Professionally**: Creates clean, structured changelog entries
5. **Filters Noise**: Excludes internal commits (refactoring, tests, etc.)
6. **Follows Best Practices**: Applies changelog guidelines and your brand voice

## Collect the commits between two release tags

Applies when: A Git release or changelog covers the changes shipped between an earlier tag and a later tag.
Inputs: A repository containing both release tags, and the old and new tag names.
Output: An ordered list of the included commit IDs and subjects for drafting customer release notes.

Run this in the repository, setting the tag names to the requested releases. Resolving the full tag refs avoids ambiguity with branches. Git's two-dot range includes commits reachable from the newer tag that are absent from the earlier tag, including commits brought in by merges.

```sh
previous_tag=v1.4.0
released_tag=v1.5.0
previous=$(git rev-parse --verify --end-of-options "refs/tags/${previous_tag}^{commit}") &&
released=$(git rev-parse --verify --end-of-options "refs/tags/${released_tag}^{commit}") &&
git log --reverse --format='%H%x09%s' "$previous..$released" --
```

Check that the references resolved and the command succeeded. Use `git show --stat <commit>` and the associated pull request to clarify ambiguous subjects. Record the full commit IDs beside the draft entries for review.

## Group enhancements and fixes in customer release notes

Applies when: A release announcement needs separate groups for new features, improvements and bug fixes.
Inputs: The included Git changes and evidence of their customer-visible effects.
Output: A changelog draft with enhancements under Added or Changed and fixes under Fixed.

1. Identify what a customer can do now or what behaves differently for each change. Confirm the outcome from the diff, pull request or test when the commit subject is vague.
2. Group new capabilities under **Added**, enhancements to existing features under **Changed**, and restored expected behavior under **Fixed**. A conventional commit prefix is a clue. Classify by actual user impact.
3. Combine commits implementing the same change into one entry. Write each fix as a concrete outcome, such as “Large attachments now upload successfully.” Keep its supporting commit IDs in the review copy.

## Omit implementation-only chores from the published notes

Applies when: A customer-facing release must exclude internal maintenance, refactoring, tests, build work or implementation-only chores.
Inputs: The release range, the draft entries and the intended audience.
Output: Public notes containing user-visible changes, plus a review record for omitted commits.

1. For each candidate chore, check the diff and linked issue for a change to the shipped product, published documentation or supported behavior. Omit implementation-only work when customer behavior is unchanged. A test-runner upgrade with identical product behavior belongs in the internal review record.
2. Keep a change labeled `chore` or `refactor` if it fixes a customer-visible problem. For example, a build change that restores a missing downloadable asset belongs under **Fixed**.
3. Compare the final groups to the original commit list. Account for each commit as a published entry, supporting work for another entry, or an omission with a reason.

## How to Use

### Basic Usage

From your project repository:

```
Create a changelog from commits since last release
```

```
Generate changelog for all commits from the past week
```

```
Create release notes for version 2.5.0
```

### With Specific Date Range

```
Create a changelog for all commits between March 1 and March 15
```

### With Custom Guidelines

```
Create a changelog for commits since v2.4.0, using my changelog 
guidelines from CHANGELOG_STYLE.md
```

## Example

**User**: "Create a changelog for commits from the past 7 days"

**Output**:
```markdown
# Updates - Week of March 10, 2024

## ✨ New Features

- **Team Workspaces**: Create separate workspaces for different 
  projects. Invite team members and keep everything organized.

- **Keyboard Shortcuts**: Press ? to see all available shortcuts. 
  Navigate faster without touching your mouse.

## 🔧 Improvements

- **Faster Sync**: Files now sync 2x faster across devices
- **Better Search**: Search now includes file contents, not just titles

## 🐛 Fixes

- Fixed issue where large images wouldn't upload
- Resolved timezone confusion in scheduled posts
- Corrected notification badge count
```

**Inspired by:** Manik Aggarwal's use case from Lenny's Newsletter

## Tips

- Run from your git repository root
- Specify date ranges for focused changelogs
- Use your CHANGELOG_STYLE.md for consistent formatting
- Review and adjust the generated changelog before publishing
- Save output directly to CHANGELOG.md

## Related Use Cases

- Creating GitHub release notes
- Writing app store update descriptions
- Generating email updates for users
- Creating social media announcement posts

