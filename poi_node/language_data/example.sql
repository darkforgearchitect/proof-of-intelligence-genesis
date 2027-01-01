CREATE TABLE lesson (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    language text NOT NULL,
    body text NOT NULL CHECK (length(body) > 0),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX lesson_language ON lesson (language, created_at DESC);

SELECT language, count(*) AS lessons
FROM lesson
GROUP BY language
ORDER BY lessons DESC;
