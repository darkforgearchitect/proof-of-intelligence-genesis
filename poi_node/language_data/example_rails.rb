# db/migrate/20260101000000_create_articles.rb
class CreateArticles < ActiveRecord::Migration[8.0]
  def change
    create_table :articles do |t|
      t.references :author, null: false, foreign_key: { to_table: :users }
      t.string :title, null: false
      t.text :body, null: false
      t.integer :status, null: false, default: 0
      t.timestamps
    end
    add_index :articles, [:status, :created_at]
  end
end

# app/models/article.rb
class Article < ApplicationRecord
  belongs_to :author, class_name: "User"
  enum :status, { draft: 0, published: 1 }
  validates :title, presence: true, length: { maximum: 200 }
  validates :body, presence: true
  scope :newest, -> { order(created_at: :desc) }
end

# app/controllers/articles_controller.rb
class ArticlesController < ApplicationController
  before_action :require_author, only: :create
  rate_limit to: 20, within: 1.minute, only: :create

  def index
    @articles = Article.published.newest.includes(:author).limit(50)
  end

  def create
    @article = current_user.articles.build(article_params)
    if @article.save
      redirect_to @article, notice: "Saved."
    else
      render :new, status: :unprocessable_content
    end
  end

  private

  def require_author
    head :forbidden unless current_user
  end

  def article_params
    params.expect(article: [:title, :body])
  end
end
