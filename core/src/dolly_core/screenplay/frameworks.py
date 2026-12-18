"""Story-structure frameworks for the beat sheet (and, later, the script doctor's reference library)."""

FRAMEWORKS = {
    "three_act": {
        "name": "Three-act structure",
        "beats": [
            ("setup", "Setup", "The ordinary world, the protagonist and what they want."),
            ("inciting", "Inciting incident", "The event that disrupts the ordinary world."),
            ("plot_point_1", "Plot point 1", "The protagonist commits; the story turns into act two."),
            ("midpoint", "Midpoint", "A reversal or revelation that raises the stakes."),
            ("plot_point_2", "Plot point 2", "The low point; everything seems lost."),
            ("climax", "Climax", "The final confrontation where the central question is answered."),
            ("resolution", "Resolution", "The new normal after the climax."),
        ],
    },
    "save_the_cat": {
        "name": "Save the Cat",
        "beats": [
            ("opening_image", "Opening image", "A snapshot of the 'before'."),
            ("theme_stated", "Theme stated", "Someone hints at what the story is about."),
            ("setup", "Setup", "The hero's world and what's missing."),
            ("catalyst", "Catalyst", "Life-changing event."),
            ("debate", "Debate", "Should the hero go? Doubt and hesitation."),
            ("break_into_two", "Break into two", "The hero chooses to act."),
            ("b_story", "B story", "A secondary story, often carrying the theme."),
            ("fun_and_games", "Fun and games", "The promise of the premise."),
            ("midpoint", "Midpoint", "False victory or false defeat; stakes rise."),
            ("bad_guys_close_in", "Bad guys close in", "Pressure mounts inside and out."),
            ("all_is_lost", "All is lost", "The lowest point."),
            ("dark_night", "Dark night of the soul", "The hero wallows, then finds the answer."),
            ("break_into_three", "Break into three", "The solution is found."),
            ("finale", "Finale", "The hero applies the lesson and wins (or loses)."),
            ("final_image", "Final image", "The 'after', mirroring the opening image."),
        ],
    },
    "story_circle": {
        "name": "Story circle",
        "beats": [
            ("you", "You", "A character in a zone of comfort."),
            ("need", "Need", "But they want something."),
            ("go", "Go", "They enter an unfamiliar situation."),
            ("search", "Search", "They adapt to it."),
            ("find", "Find", "They get what they wanted."),
            ("take", "Take", "They pay a heavy price for it."),
            ("return", "Return", "They return to their familiar situation."),
            ("change", "Change", "Having changed."),
        ],
    },
}
