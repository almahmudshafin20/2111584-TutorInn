"""Content removal used by Admin moderation."""

from sqlalchemy.orm import Session

from ..models import InterestResponse, LearningPost


def remove_tutoring_request(db: Session, post_id: int) -> bool:
    post = db.get(LearningPost, post_id)
    if post is None:
        return False
    db.query(InterestResponse).filter_by(post_id=post_id).delete(synchronize_session=False)
    db.delete(post)
    return True
