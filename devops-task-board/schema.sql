-- Runs once, when the tasks table does not exist yet.
CREATE TABLE tasks (
    id    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    title text NOT NULL CHECK (char_length(title) BETWEEN 1 AND 120),
    done  boolean NOT NULL DEFAULT false
);

INSERT INTO tasks (title, done) VALUES
    ('Build Docker image', true),
    ('Deploy application to Kubernetes', false),
    ('Configure Prometheus monitoring', false);
