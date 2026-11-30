"""Publication is a single owner transaction implemented by ResultRepository."""
def publish(repository,run_id,payload,manifest,summary):
    repository.publish(run_id,payload,manifest,summary)
