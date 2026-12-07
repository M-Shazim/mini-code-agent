# Library Loans: Architecture

## Requirements
| ID | Requirement |
|----|-------------|
| R1 | Staff can add books (ISBN, title) and members (member id, name). Adding an existing ISBN or member id is an error. |
| R2 | A member can borrow an available book. A book on loan cannot be lent again. |
| R3 | A member can have at most 3 books on loan at the same time. |
| R4 | A returned book becomes available again. Returning a book that is not on loan is an error. |
| R5 | Staff can list the ISBNs a member has on loan, sorted. |
| R6 | All data can be saved to a JSON file and loaded back, keeping books, members and loans. |

## Class view
```plantuml
@startuml
class Library {
  +add_book(isbn: str, title: str)
  +add_member(member_id: str, name: str)
  +lend(isbn: str, member_id: str)
  +return_book(isbn: str)
  +loans_of(member_id: str): list[str]
  +save(path: str)
  +{static} load(path: str): Library
}
class Book { isbn: str; title: str; borrower: str | None }
class Member { member_id: str; name: str }
class LoanError
Library "1" o-- "*" Book
Library "1" o-- "*" Member
LoanError --|> Exception
@enduml
```

Errors (R1, R2, R3, R4, and unknown ISBNs or member ids) raise `LoanError`.
