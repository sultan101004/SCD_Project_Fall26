CREATE TABLE student_profiles (
    profile_key text PRIMARY KEY,
    goal text NOT NULL CHECK (goal IN ('startup', 'portfolio', 'course_project')),
    available_hours double precision NOT NULL
        CHECK (available_hours >= 0 AND available_hours < 'Infinity'::double precision)
);
