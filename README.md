# GitOps branch

Argo CD deploys whatever is in `task-board/` on this branch. It syncs about once a
minute, deletes what is removed here, and undoes manual changes in the cluster.

- Application code, pipelines and setup scripts live on `main`.
- The release workflow commits new image tags here. Do not edit `newTag` by hand.
- To roll back, `git revert` the "Deploy image" commit and push.

Preview the result with `kubectl kustomize task-board`.
